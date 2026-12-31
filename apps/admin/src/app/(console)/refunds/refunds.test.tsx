import { ApiError, type Refund } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

const at = (time: string) => `2026-12-24T${time}:00+01:00`;
/** As `GET /v1/admin/refunds` answers. */
const refund = (over: Partial<Refund>): Refund => ({
  id: "rf1", order_id: "0f9e6fac4c6d", payment_id: "p1", amount_kobo: 550_000, reason: "Support ticket HELP-YRQA4E: Something was missing", reason_code: "missing_item",
  reason_label: "Something was missing", parts: { food: 550_000 }, lines: [{ line: 0, quantity: 1 }], shop_kobo: 0, rider_kobo: 0, liability: "restaurant",
  stage: "after_completion", status: "requested", requested_by: "support-1", requested_by_name: "Bola Support", decided_by: null, decided_by_name: null,
  decision_note: null, ticket_id: "t1", provider_note: null, provider_refund_id: null, sent_to: null, sent_at: null, created_at: at("14:20"),
  decided_at: null, completed_at: null, ...over,
});
const FAILED = refund({
  id: "rf2", amount_kobo: 810_000, reason: "No rider", reason_code: "no_rider", reason_label: "No rider was found", parts: { food: 700_000, delivery: 110_000 }, lines: [],
  liability: "platform", status: "failed", requested_by: "system", requested_by_name: null, decided_by: "fin-9", decided_by_name: "Ngozi Finance", decided_at: at("15:00"),
  decision_note: "Checked with the kitchen", provider_note: "provider error: Insufficient balance", shop_kobo: 600_000, rider_kobo: 60_000,
});
const SENT = refund({ id: "rf3", amount_kobo: 90_000, status: "processing", requested_by: "customer", requested_by_name: null, decided_by: "system", provider_note: "no answer from the payment provider: timeout", sent_at: at("14:30") });
const NEEDS = refund({
  id: "rf4", amount_kobo: 1_772_000, status: "needs_attention", requested_by: "customer", requested_by_name: null, decided_by: "system",
  provider_note: "the payment provider needs the customer's bank details to send this refund", provider_refund_id: "sbx_rf_2",
});
let rows: Refund[] = [];
let permissions: string[] = [];
const FINANCE = ["refunds:request", "refunds:approve", "payments:read"];
const api = {
  me: { get: vi.fn(async () => ({ uid: "fin-1", permissions })) },
  banks: vi.fn(async () => [{ code: "044", name: "Access Bank" }, { code: "057", name: "Zenith Bank" }]),
  admin: {
    refunds: vi.fn(async (status?: string) => rows.filter((r) => !status || r.status === status)),
    decideRefund: vi.fn(async (_id: string, _approve: boolean, _note?: string, _number?: string): Promise<Refund> => refund({ status: "succeeded" })),
    retryRefund: vi.fn(async (_id: string): Promise<Refund> => ({ ...FAILED, status: "processing" })),
    refundOutcome: vi.fn(async (_id: string, _made: boolean, _note: string, _number?: string): Promise<Refund> => ({ ...SENT, status: "succeeded" })),
    refundBankDetails: vi.fn(async (_id: string, body: { confirm?: boolean }): Promise<object> => ({
      bank_name: "Access Bank", account_name: "ADA OBI", sent: !!body.confirm, ...(body.confirm ? { refund: { ...NEEDS, status: "processing" } } : {}),
    })),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));
const query = { value: "" };
const replace = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace }), useSearchParams: () => new URLSearchParams(query.value) }));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: ReactNode }) => <a href={href}>{children}</a> }));

const { default: RefundsPage } = await import("./page");
function show() {
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}><RefundsPage /></QueryClientProvider>);
}
/** The line of the refund of this amount, once it and the buttons are there. */
const row = async (amount: string) => within((await screen.findByText(amount, { selector: "td strong" })).closest("tr")!);
const open = async (amount: string, name: string) => {
  const opener = await (await row(amount)).findByRole("button", { name });
  opener.focus();
  fireEvent.click(opener);
  return within(screen.getByRole("dialog"));
};
const NUMBER = "The refund's number at the payment provider";
const fill = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

beforeEach(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
  permissions = FINANCE;
  rows = [SENT, FAILED, NEEDS, refund({})];
  query.value = "";
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("the refunds", () => {
  it("that are not finished come first, with why, who asked, who decided and what the notes say", async () => {
    show();
    const first = await row("₦5,500");
    expect(api.admin.refunds.mock.calls).toEqual([["requested"], ["needs_attention"], ["failed"], ["approved"], ["processing"]]);
    expect(screen.getAllByRole("row").slice(1).map((tr) => within(tr).getByText(/^₦[\d,]+$/, { selector: "strong" }).textContent)).toEqual(["₦5,500", "₦17,720", "₦8,100", "₦900"]);
    for (const text of [
      "24 Dec, 2:20 PM", "Items ₦5,500", "The shop bears it", "Something was missing", "Support ticket HELP-YRQA4E: Something was missing", "About 1 thing of the order",
      "Asked for by Bola Support", "Waits for a decision",
    ]) expect(first.getByText(text)).toBeTruthy();
    expect(first.getByRole("link", { name: "Order 0f9e6fac" }).getAttribute("href")).toBe("/orders/0f9e6fac4c6d");

    const failed = await row("₦8,100");
    for (const text of [
      "No rider was found", "Yummy Chops bears it", "Items ₦7,000 · Delivery ₦1,100", "The shop is paid ₦6,000 all the same.", "The rider is paid ₦600 all the same.",
      "Asked for by the system", "Our note: Checked with the kitchen", "Did not go through", "provider error: Insufficient balance",
    ]) expect(failed.getByText(text)).toBeTruthy();
    expect(failed.getByText(/Decided by Ngozi Finance/).textContent).toBe("Decided by Ngozi Finance, 24 Dec, 3:00 PM");
    expect((await row("₦17,720")).getByText("Its number at the payment provider: sbx_rf_2")).toBeTruthy();
    expect((await row("₦900")).getByText("Sent on 24 Dec, 2:30 PM")).toBeTruthy(); // within an hour nothing can be said about it yet
    expect(first.queryByText(/^Sent/)).toBeNull();
  });

  it("says which things it is about, and what else went back or may for the same order, before somebody agrees", async () => {
    const other = (over: object) => ({ id: "x", amount_kobo: 250_000, status: "succeeded", reason_label: "Something was missing", things: [{ name: "Chapman", quantity: 1 }], created_at: at("13:00"), ...over });
    rows = [refund({
      order_code: "WQK77U", things: [{ name: "Jollof rice", quantity: 2 }, { name: "Chapman", quantity: 1 }],
      others: [other({}), other({ id: "y", amount_kobo: 50_000, status: "requested", reason_label: null, things: [] })],
    })];
    show();
    const first = await row("₦5,500");
    expect(first.getByRole("link", { name: "Order #WQK77U" }).getAttribute("href")).toBe("/orders/0f9e6fac4c6d");
    expect(first.getByText("2 × Jollof rice, 1 × Chapman")).toBeTruthy();
    const others = "Also for this order: ₦2,500 paid back for 1 × Chapman (Something was missing); ₦500 requested";
    expect(first.getByText(others)).toBeTruthy();
    const box = await open("₦5,500", "Approve");
    expect(box.getByText(others)).toBeTruthy();
    expect(screen.getByRole("dialog").textContent).toContain("₦5,500 for the customer. Something was missing: 2 × Jollof rice, 1 × Chapman");
  });

  it("asks for bank details only while they are missing, and says a reason once", async () => {
    query.value = "status=";
    rows = [NEEDS, { ...NEEDS, id: "rf6", amount_kobo: 120_000, status: "succeeded", reason: "Something was missing" }];
    show();
    expect((await row("₦17,720")).getByText(NEEDS.provider_note!)).toBeTruthy();
    const back = await row("₦1,200");
    expect(back.queryByText(NEEDS.provider_note!)).toBeNull();
    expect(back.getAllByText("Something was missing")).toHaveLength(1);
  });

  it("can be looked at by status, also those that were called off or are from before the reasons", async () => {
    query.value = "status=";
    rows = [
      refund({
        status: "called_off", sent_to: "Access Bank ••••6789", sent_at: at("14:25"),
        provider_note: "₦5,000 of it had gone back on the payment provider's own pages; the rest is a refund of its own",
      }),
      { id: "old", order_id: null, payment_id: "p9", amount_kobo: 100_000, reason: "Paid twice", liability: "platform", stage: "before_completion", status: "succeeded", requested_by: "provider", decided_by: null, decision_note: null, created_at: at("10:00"), completed_at: at("10:05") },
    ];
    show();
    expect((await row("₦5,500")).getByText("Called off: the money had gone back another way")).toBeTruthy();
    expect(screen.getByText("₦5,000 of it had gone back on the payment provider's own pages; the rest is a refund of its own")).toBeTruthy();
    expect(within(screen.getByLabelText("Status")).getByRole("option", { name: "Called off" })).toBeTruthy();
    expect(screen.getByText("Sent to Access Bank ••••6789 on 24 Dec, 2:25 PM")).toBeTruthy();
    expect(api.admin.refunds.mock.calls).toEqual([[undefined]]);
    const old = await row("₦1,000");
    for (const text of ["No order", "Paid twice", "Asked for by the customer's bank", "Paid back", "24 Dec, 10:05 AM"]) expect(old.getByText(text)).toBeTruthy();
    await waitFor(() => expect(screen.getByText("What to do")).toBeTruthy());
    expect(screen.queryAllByRole("button")).toEqual([]); // nothing to do about either of them
    fill("Status", "failed");
    expect(replace).toHaveBeenCalledWith("/refunds?status=failed");
  });

  it("offer nothing to a role that may only ask for them", async () => {
    permissions = ["refunds:request"];
    show();
    await row("₦5,500");
    await act(() => new Promise((done) => setTimeout(done, 20)));
    expect(screen.queryByText("What to do")).toBeNull();
    expect(screen.queryAllByRole("button")).toEqual([]);
  });

  it("can be asked for again, and say so when they could not be checked", async () => {
    api.admin.refunds.mockRejectedValue(new ApiError(503, "unavailable", "The server is busy"));
    show();
    expect(await screen.findByText("The server is busy")).toBeTruthy();
    api.admin.refunds.mockImplementation(async () => []);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("No refund waits for anybody")).toBeTruthy();
    api.admin.refunds.mockImplementation(async (status) => rows.filter((r) => !status || r.status === status));
  });
});

describe("a decision about a refund", () => {
  it("is made once, with a note, and says how the refund is afterwards", async () => {
    show();
    const box = await open("₦5,500", "Approve");
    expect(screen.getByRole("dialog", { name: "Approve this refund?" }).textContent).toContain("₦5,500 for the customer. Something was missing");
    expect(box.queryByText(/You asked for this refund yourself/)).toBeNull();
    fill("Note (optional)", " Photo shows it ");
    rows = [SENT];
    const approve = box.getByRole("button", { name: "Approve ₦5,500" });
    fireEvent.click(approve);
    fireEvent.click(approve);
    expect((await screen.findByText("The refund of ₦5,500 was paid back.")).getAttribute("role")).toBe("status");
    expect(api.admin.decideRefund.mock.calls).toEqual([["rf1", true, "Photo shows it", undefined]]);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByText("₦5,500", { selector: "td strong" })).toBeNull(); // the list was read again
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("heading", { name: "Refunds" }).closest('[tabindex="-1"]'))); // its button is gone
  });

  it("can be no, also about one's own request, and nothing happens when the dialog is closed", async () => {
    rows = [refund({ requested_by: "fin-1", requested_by_name: "Ada Finance" })];
    api.admin.decideRefund.mockResolvedValueOnce(refund({ status: "rejected" }));
    show();
    expect(await screen.findByText("Asked for by you")).toBeTruthy();
    fireEvent.click((await open("₦5,500", "Approve")).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Approve" }));
    expect(api.admin.decideRefund).not.toHaveBeenCalled();

    const box = await open("₦5,500", "Don't approve");
    expect(box.getByText("The customer does not get this money back. Their request opens again, and support reads your note there.")).toBeTruthy();
    expect(box.queryByText(/You asked for this refund yourself/)).toBeNull();
    fireEvent.click(box.getByRole("button", { name: "Don't approve it" }));
    expect(await screen.findByText("The refund of ₦5,500 was not approved.")).toBeTruthy();
    expect(api.admin.decideRefund.mock.calls).toEqual([["rf1", false, undefined, undefined]]);
  });

  it("puts one that was made at the payment provider already on the books: with its number there, and nothing is sent", async () => {
    show();
    const box = await open("₦5,500", "Approve");
    expect(screen.queryByLabelText(NUMBER)).toBeNull();
    fireEvent.click(box.getByRole("checkbox", { name: "It was made on the payment provider's own pages already" }));
    expect(box.getByText(/^Then nothing is sent a second time\./)).toBeTruthy();
    expect(box.queryByRole("button", { name: /^Approve/ })).toBeNull(); // no money goes out
    const save = box.getByRole<HTMLButtonElement>("button", { name: "Put it on our books" });
    fill(NUMBER, "  ");
    expect(save.disabled).toBe(true);
    const words = "The payment provider has no refund with that number";
    api.admin.decideRefund.mockRejectedValueOnce(new ApiError(422, "validation_failed", words, { field: "provider_refund_id" }));
    fill(NUMBER, " 4711 ");
    fireEvent.click(save);
    expect((await box.findByRole("alert")).textContent).toBe(words); // at the field, and only there
    expect(screen.getByLabelText(NUMBER).getAttribute("aria-invalid")).toBe("true");
    fill(NUMBER, "4712");
    fireEvent.click(save);
    fireEvent.click(save);
    expect(await screen.findByText("The refund of ₦5,500 was paid back.")).toBeTruthy();
    expect(api.admin.decideRefund.mock.calls).toEqual([["rf1", true, undefined, "4711"], ["rf1", true, undefined, "4712"]]);
  });

  it("can't be said to be made already to an older server, which would send the money all the same", async () => {
    const { provider_refund_id: _unknown, ...before } = refund({});
    rows = [before];
    show();
    const box = await open("₦5,500", "Approve");
    expect(box.queryByRole("checkbox")).toBeNull();
    expect(box.getByRole("button", { name: "Approve ₦5,500" })).toBeTruthy();
  });

  it("sends the money after all when that was ticked by mistake", async () => {
    show();
    const box = await open("₦5,500", "Approve");
    const tick = box.getByRole("checkbox");
    fireEvent.click(tick);
    fill(NUMBER, "4711");
    api.admin.decideRefund.mockRejectedValueOnce(new ApiError(422, "validation_failed", "That number belongs to another refund", { field: "provider_refund_id" }));
    fireEvent.click(box.getByRole("button", { name: "Put it on our books" }));
    await box.findByRole("alert");
    fireEvent.click(tick);
    expect([screen.queryByLabelText(NUMBER), box.queryByRole("alert")]).toEqual([null, null]); // what was wrong with the number is over
    fireEvent.click(box.getByRole("button", { name: "Approve ₦5,500" }));
    expect(await screen.findByText("The refund of ₦5,500 was paid back.")).toBeTruthy();
    expect(api.admin.decideRefund.mock.calls.at(-1)).toEqual(["rf1", true, undefined, undefined]);
  });

  it("about one's own request says before that somebody else has to agree, and shows the server's words", async () => {
    rows = [refund({ requested_by: "fin-1" })];
    show();
    const box = await open("₦5,500", "Approve");
    expect(await box.findByText(/You asked for this refund yourself, so somebody else who looks after the money has to agree to it/)).toBeTruthy();
    const words = "You asked for this refund yourself. Somebody else who looks after the money has to agree to it.";
    api.admin.decideRefund.mockRejectedValueOnce(new ApiError(403, "own_request", words));
    fireEvent.click(box.getByRole("button", { name: "Approve ₦5,500" })); // it can work: when nobody else is there
    expect((await box.findByText(words)).getAttribute("role")).toBe("alert");
    expect(box.queryByText("Something went wrong")).toBeNull();
  });

  it("that fails after the dialog was closed is still said, and the list is read again", async () => {
    show();
    const box = await open("₦5,500", "Approve");
    let refuse: (error: Error) => void = () => undefined;
    api.admin.decideRefund.mockImplementationOnce(() => new Promise((_, fail) => { refuse = fail; }));
    fireEvent.click(box.getByRole("button", { name: "Approve ₦5,500" }));
    fireEvent.click(box.getByRole("button", { name: "Close" }));
    await waitFor(() => expect(api.admin.decideRefund).toHaveBeenCalled());
    expect((await row("₦8,100")).getByRole<HTMLButtonElement>("button", { name: "Try again" }).disabled).toBe(true); // one at a time
    const before = api.admin.refunds.mock.calls.length;
    await act(async () => refuse(new ApiError(422, "validation_failed", "Refund is already approved")));
    expect(await screen.findByText("The refund of ₦5,500: Refund is already approved")).toBeTruthy();
    await waitFor(() => expect(api.admin.refunds.mock.calls.length).toBeGreaterThan(before));
    await open("₦8,100", "Try again");
    expect(screen.queryByText(/Refund is already approved/)).toBeNull(); // that was about another one
  });
});

describe("a refund that did not go through", () => {
  it.each([["succeeded", "was paid back"], ["called_off", "was called off: the money had gone back another way"], ["failed", "did not go through"]])(
    "can be tried again, and says when it is %s", async (status, words) => {
      api.admin.retryRefund.mockResolvedValueOnce({ ...FAILED, status });
      show();
      const box = await open("₦8,100", "Try again");
      expect(box.getByText(/it is not sent a second time/)).toBeTruthy();
      expect(api.admin.retryRefund).not.toHaveBeenCalled();
      fireEvent.click(box.getByRole("button", { name: "Send ₦8,100 again" }));
      expect(await screen.findByText(`The refund of ₦8,100 ${words}.`)).toBeTruthy();
      expect(api.admin.retryRefund.mock.calls).toEqual([["rf2"]]);
    });

  it("can have been made by hand: with what was found and its number there, and nothing is sent", async () => {
    show();
    const box = await open("₦8,100", "It was made already");
    expect(screen.getByRole("dialog", { name: "Was this refund made already?" }).textContent).toContain("Then nothing is sent a second time.");
    expect(box.queryByRole("radio")).toBeNull(); // that ours did not go through is known
    const save = box.getByRole<HTMLButtonElement>("button", { name: "Put it on our books" });
    const found = "Ngozi made it there on 24 December";
    fill("What did you find?", found);
    expect(save.disabled).toBe(true); // both are needed
    fill(NUMBER, " 4711 ");
    fill("What did you find?", " yes ");
    expect(save.disabled).toBe(true);
    fill("What did you find?", found);
    const words = "Refund 4711 at the payment provider is about ₦9,000, not ₦8,100";
    api.admin.refundOutcome.mockRejectedValueOnce(new ApiError(422, "validation_failed", words, { field: "provider_refund_id" }));
    fireEvent.click(save);
    expect((await box.findByRole("alert")).textContent).toBe(words);
    fill(NUMBER, "4712");
    api.admin.refundOutcome.mockResolvedValueOnce({ ...FAILED, status: "succeeded" });
    fireEvent.click(save);
    fireEvent.click(save);
    expect(await screen.findByText("The refund of ₦8,100 was paid back.")).toBeTruthy();
    expect(api.admin.refundOutcome.mock.calls).toEqual([["rf2", true, found, "4711"], ["rf2", true, found, "4712"]]);
    expect(api.admin.retryRefund).not.toHaveBeenCalled();
  });

  it("can have been made in part by hand: that part gets on our books, and the page speaks of the rest, which is sent", async () => {
    show();
    const box = await open("₦8,100", "It was made already");
    expect(screen.getByRole("dialog").textContent).toContain("If only a part was given back there, give the number of that part: we put it on our books and send the rest.");
    fill("What did you find?", "Ngozi gave ₦5,000 back there");
    fill(NUMBER, "4711");
    const rest = { ...FAILED, id: "rf5", amount_kobo: 310_000, parts: { food: 200_000, delivery: 110_000 }, status: "processing", provider_note: null, sent_at: at("15:10") };
    api.admin.refundOutcome.mockResolvedValueOnce(rest); // another refund than the one that was clicked
    rows = [rest, NEEDS, refund({})];
    fireEvent.click(box.getByRole("button", { name: "Put it on our books" }));
    expect((await screen.findByText("The refund of ₦3,100 is on its way.")).getAttribute("role")).toBe("status");
    expect(screen.queryByText("₦8,100", { exact: false })).toBeNull();
    expect((await row("₦3,100")).getByRole("button", { name: "Look it up" })).toBeTruthy();
    expect(api.admin.refundOutcome.mock.calls).toEqual([["rf2", true, "Ngozi gave ₦5,000 back there", "4711"]]);
  });
});

describe("a refund that the payment provider never settled", () => {
  it("is looked up: what was found, and its number there when the server needs it", async () => {
    show();
    const box = await open("₦900", "Look it up");
    const save = box.getByRole<HTMLButtonElement>("button", { name: "Save what I found" });
    fill("What did you find?", "It is in their list");
    expect(save.disabled).toBe(true); // nobody is taken at a word that they did not say
    fireEvent.click(box.getByRole("radio", { name: "The money went back" }));
    fill("What did you find?", " yes ");
    expect(save.disabled).toBe(true);
    fill("What did you find?", "It is in their list");
    expect(screen.queryByLabelText(NUMBER)).toBeNull();

    const missing = "We can't find this refund at the payment provider. Give the number that it has there";
    api.admin.refundOutcome.mockRejectedValueOnce(new ApiError(422, "validation_failed", missing, { field: "provider_refund_id" }));
    fireEvent.click(save);
    const number = await screen.findByLabelText(NUMBER);
    expect(screen.getAllByText(missing)).toHaveLength(1); // at the field
    expect(number.getAttribute("aria-invalid")).toBe("true");
    api.admin.refundOutcome.mockRejectedValueOnce(new ApiError(422, "validation_failed", "That number belongs to another refund"));
    fill(NUMBER, " 4711 ");
    fireEvent.click(save);
    expect(await box.findByText("That number belongs to another refund")).toBeTruthy();
    fill(NUMBER, "4712");
    fireEvent.click(save);
    fireEvent.click(save);
    expect(await screen.findByText("The refund of ₦900 was paid back.")).toBeTruthy();
    expect(api.admin.refundOutcome.mock.calls).toEqual([
      ["rf3", true, "It is in their list", undefined], ["rf3", true, "It is in their list", "4711"], ["rf3", true, "It is in their list", "4712"],
    ]);
  });

  it("can't be called not made while the provider may still be working on it", async () => {
    show();
    const box = await open("₦900", "Look it up");
    fireEvent.click(box.getByRole("radio", { name: "The money did not go back" }));
    fill("What did you find?", "Not in their list");
    const words = "This refund was sent less than an hour ago, and the payment provider may still be working on it. Look again later";
    api.admin.refundOutcome.mockRejectedValueOnce(new ApiError(409, "still_running", words));
    const before = api.admin.refunds.mock.calls.length;
    fireEvent.click(box.getByRole("button", { name: "Save what I found" }));
    expect((await box.findByText(words)).getAttribute("role")).toBe("alert");
    expect(box.queryByText("Something went wrong")).toBeNull(); // nothing did
    expect(api.admin.refundOutcome.mock.calls).toEqual([["rf3", false, "Not in their list", undefined]]);
    await waitFor(() => expect(api.admin.refunds.mock.calls.length).toBeGreaterThan(before)); // it may be further now
  });
});

describe("a refund that needs the customer's bank details", () => {
  it("is sent only after a yes to the name on the account", async () => {
    show();
    const box = await open("₦17,720", "Enter bank details");
    await screen.findByRole("option", { name: "Access Bank" });
    const check = box.getByRole<HTMLButtonElement>("button", { name: "Check the account" });
    fill("Bank", "044");
    fill("Account number", "01234 5678x");
    expect(screen.getByLabelText<HTMLInputElement>("Account number").value).toBe("012345678");
    expect(check.disabled).toBe(true);
    fill("Account number", "0123456789");
    fireEvent.click(check);
    expect((await box.findByText("ADA OBI")).closest("p")!.textContent).toBe("ADA OBIAccess Bank0123456789");
    expect(screen.getByRole("dialog", { name: "Is this the customer's account?" })).toBeTruthy();

    // Another number: what was found about the first one does not count for it.
    fireEvent.click(box.getByRole("button", { name: "No, change it" }));
    fill("Account number", "0123456780");
    api.admin.refundBankDetails.mockRejectedValueOnce(new ApiError(422, "validation_failed", "The bank did not recognise that account. Check the number and the bank"));
    fireEvent.click(box.getByRole("button", { name: "Check the account" }));
    expect(await box.findByText("The bank did not recognise that account. Check the number and the bank")).toBeTruthy();
    expect(screen.getByLabelText<HTMLInputElement>("Account number").value).toBe("0123456780");
    fireEvent.click(box.getByRole("button", { name: "Check the account" }));
    const send = await box.findByRole("button", { name: "Yes, send ₦17,720" });
    fireEvent.click(send);
    fireEvent.click(send);
    expect(await screen.findByText("The refund of ₦17,720 is on its way.")).toBeTruthy();
    const account = { bank_code: "044", account_number: "0123456780" };
    expect(api.admin.refundBankDetails.mock.calls).toEqual([
      ["rf4", { ...account, account_number: "0123456789" }], ["rf4", account], ["rf4", account], ["rf4", { ...account, confirm: true }],
    ]);
  });

  it("can ask for the banks again", async () => {
    api.banks.mockRejectedValueOnce(new ApiError(503, "unavailable", "The list of banks can't be read right now"));
    show();
    const box = await open("₦17,720", "Enter bank details");
    expect(await box.findByText("The list of banks can't be read right now")).toBeTruthy();
    fireEvent.click(box.getByRole("button", { name: "Try again" }));
    expect(await box.findByRole("option", { name: "Zenith Bank" })).toBeTruthy();
  });
});
