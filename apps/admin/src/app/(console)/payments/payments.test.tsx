import { ApiError, type PaymentView } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

/** As `GET /v1/admin/payments` answers. */
const payment = (over: Partial<PaymentView>): PaymentView => ({
  id: "p1", order_id: "0f9e6fac4c6d", purpose: "order", provider: "paystack", reference: "YC-1", amount_kobo: 1_772_000, status: "succeeded",
  paid_at: "2026-12-24T14:20:00+01:00", refunded_kobo: 0, created_at: "2026-12-24T14:20:00+01:00", failure_reason: null, channel: "card", received_kobo: null, ...over,
});
const FLAGGED = payment({ id: "p2", reference: "YC-2", status: "flagged", received_kobo: 1_767_000, failure_reason: "amount_mismatch", channel: null, paid_at: null });
let rows: PaymentView[] = [];
let permissions: string[] = [];
const some = async (status?: string) => rows.filter((p) => (status ? p.status === status : p.id !== "old"));
const api = {
  me: { get: vi.fn(async () => ({ uid: "fin-1", permissions })) },
  admin: {
    payments: vi.fn(some),
    resolvePayment: vi.fn(async (_id: string, _action: string, _note: string) =>
      payment({ id: "p2", reference: "YC-2", amount_kobo: 1_767_000, received_kobo: 1_767_000, refunded_kobo: 1_767_000, failure_reason: "amount_mismatch" })),
    askPaymentBack: vi.fn(async (_id: string, _reason: string, amount_kobo = 150_000) => ({ id: "f1", amount_kobo })),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));
const query = { value: "" };
const replace = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace }), useSearchParams: () => new URLSearchParams(query.value) }));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: ReactNode }) => <a href={href}>{children}</a> }));

const { default: PaymentsPage } = await import("./page");
function show() {
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}><PaymentsPage /></QueryClientProvider>);
}
const row = async (reference: string) => within((await screen.findByText(reference)).closest("tr")!);
const references = () => screen.getAllByText(/^YC-/, { selector: "td p" }).map((p) => p.textContent);
const NOTE = "What did you find out?";
const fill = (value: string) => fireEvent.change(screen.getByLabelText(NOTE), { target: { value } });

beforeEach(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
  permissions = ["payments:read", "refunds:approve"];
  rows = [payment({}), FLAGGED];
  query.value = "";
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("the payments", () => {
  it("start with those that somebody has to decide about, however old they are", async () => {
    rows = [payment({}), FLAGGED, payment({ id: "old", reference: "YC-0", status: "flagged", failure_reason: "amount_mismatch,currency_mismatch", received_kobo: 5_000 })];
    show();
    const flagged = await row("YC-2");
    expect(references()).toEqual(["YC-2", "YC-0", "YC-1"]); // the server's newest ones do not have the old one any more
    for (const text of ["₦17,720", "₦17,670 arrived", "Flagged", "Another amount arrived than was asked for"]) expect(flagged.getByText(text)).toBeTruthy();
    const old = await row("YC-0");
    expect(old.getByText("It came in another currency")).toBeTruthy();
    expect(old.queryByText(/arrived$/)).toBeNull(); // not in naira
    const paid = await row("YC-1");
    expect(paid.getByText("paystack, card")).toBeTruthy();
    expect(paid.getByText("—")).toBeTruthy();
    expect(paid.queryAllByRole("button")).toEqual([]);
    expect(paid.getByRole("link", { name: "Order 0f9e6fac" }).getAttribute("href")).toBe("/orders/0f9e6fac4c6d");
  });

  it("say why they failed, how they were paid and what they were for", async () => {
    query.value = "status=failed";
    const { received_kobo: _, channel: _c, ...before } = payment({ id: "p5", reference: "YC-5", order_id: null, purpose: "basket", status: "failed", failure_reason: "failed" });
    rows = [
      payment({ id: "p3", reference: "YC-3", status: "failed", failure_reason: "Declined by the bank, insufficient funds", channel: "bank_transfer", order_id: null, purpose: "plus" }),
      payment({ id: "p4", reference: "YC-4", status: "failed", failure_reason: "reversed", channel: "ussd", order_id: null, purpose: "group_share" }), before as PaymentView,
    ];
    show();
    const declined = await row("YC-3");
    for (const text of ["Declined by the bank, insufficient funds", "paystack, bank transfer", "Yummy Chops Plus", "Did not go through"]) expect(declined.getByText(text)).toBeTruthy();
    const reversed = await row("YC-4");
    for (const text of ["reversed", "paystack, USSD", "Group order share"]) expect(reversed.getByText(text)).toBeTruthy();
    const old = await row("YC-5"); // from before the channel was kept
    expect(old.getByText("Several orders")).toBeTruthy();
    expect(old.queryByText("failed")).toBeNull(); // said once
    expect(api.admin.payments.mock.calls).toEqual([["failed"]]);
    fireEvent.change(screen.getByLabelText("Status"), { target: { value: "" } });
    expect(replace).toHaveBeenCalledWith("/payments");
  });

  it("name every order that they paid by its code", async () => {
    rows = [payment({ order_id: null, purpose: "basket", orders: [{ id: "o1", code: "QM25VG" }, { id: "o2", code: "F2PK4U" }] })];
    show();
    const paid = await row("YC-1");
    expect(paid.getAllByRole("link").map((a) => [a.textContent, a.getAttribute("href")])).toEqual([["Order #QM25VG", "/orders/o1"], ["Order #F2PK4U", "/orders/o2"]]);
    expect(paid.queryByText("Several orders")).toBeNull();
  });

  it("say of a share of another payment that it is the same money", async () => {
    const orders = [{ id: "o1", code: "QM25VG" }, { id: "o2", code: "F2PK4U" }];
    rows = [
      payment({ order_id: null, purpose: "basket", orders, part_of: null }),
      ...orders.map((o, i) => payment({ id: `s${i}`, reference: `YC-1-${i + 1}`, order_id: o.id, orders: [o], part_of: "YC-1" })),
    ];
    show();
    const same = /share of payment YC-1\. It is the same money/;
    expect((await row("YC-1-2")).getByText(same)).toBeTruthy();
    expect((await row("YC-1")).queryByText(same)).toBeNull();
  });

  it("can be asked for again", async () => {
    api.admin.payments.mockRejectedValue(new ApiError(503, "unavailable", "The server is busy"));
    show();
    expect(await screen.findByText("The server is busy")).toBeTruthy();
    api.admin.payments.mockImplementation(async () => []);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("No payments")).toBeTruthy();
    api.admin.payments.mockImplementation(some);
  });
});

describe("the money for Yummy Chops Plus", () => {
  const plus = (over: Partial<PaymentView> = {}) => payment({ id: "p7", reference: "YC-7", order_id: null, purpose: "plus", amount_kobo: 150_000, ...over });
  const open = async () => {
    fireEvent.click(await (await row("YC-7")).findByRole("button", { name: "Give it back" }));
    return within(screen.getByRole("dialog", { name: "Give the money for Yummy Chops Plus back?" }));
  };
  const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
  beforeEach(() => { permissions = ["payments:read", "refunds:request"]; });

  it("is asked for at the payment, since it has no order, and waits for somebody else", async () => {
    rows = [payment({}), plus()];
    show();
    const box = await open();
    expect((await row("YC-1")).queryAllByRole("button")).toEqual([]); // an order's money goes back on the order
    const ask = box.getByRole<HTMLButtonElement>("button", { name: "Ask for it" });
    expect(ask.disabled).toBe(true);
    type("Why does it go back?", " Bought by mistake ");
    fireEvent.click(ask);
    fireEvent.click(ask);
    const said = "₦1,500 of payment YC-7 can go back: somebody else has to agree to it on the Refunds page.";
    expect((await screen.findByText(said)).getAttribute("role")).toBe("status");
    expect(api.admin.askPaymentBack.mock.calls).toEqual([["p7", "Bought by mistake", undefined]]);
    expect(api.admin.resolvePayment).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("can go back in part, and never more than what is left", async () => {
    rows = [plus({ refunded_kobo: 50_000 })];
    show();
    const box = await open();
    expect(box.getByText("₦500 went back already.")).toBeTruthy();
    type("Why does it go back?", "They could not use it for a week");
    const ask = box.getByRole<HTMLButtonElement>("button", { name: "Ask for it" });
    for (const [amount, words] of [["1000.5", "At most ₦1,000 can still go back"], ["", "Enter an amount"]]) {
      type("Amount (₦)", amount!);
      expect(box.getByText(words!)).toBeTruthy();
      expect(ask.disabled).toBe(true);
    }
    type("Amount (₦)", "350");
    api.admin.askPaymentBack.mockRejectedValueOnce(new ApiError(422, "validation_failed", "Nothing is left of this payment"));
    fireEvent.click(ask);
    expect(await box.findByText("Nothing is left of this payment")).toBeTruthy();
    expect(api.admin.askPaymentBack.mock.calls).toEqual([["p7", "They could not use it for a week", 35_000]]);
  });

  it.each([
    ["went back already", { refunded_kobo: 150_000 }, ["payments:read", "refunds:request"]],
    ["never arrived", { status: "failed" }, ["payments:read", "refunds:request"]],
    ["is somebody else's to ask for", {}, ["payments:read"]],
  ])("is not asked for when it %s", async (_why, over, may) => {
    permissions = may;
    rows = [plus(over)];
    show();
    await row("YC-7");
    await act(() => new Promise((done) => setTimeout(done, 20)));
    expect(screen.queryAllByRole("button")).toEqual([]);
  });
});

describe("a payment that is not what we asked for", () => {
  it("goes back with a note, once", async () => {
    show();
    fireEvent.click(await (await row("YC-2")).findByRole("button", { name: "Give it back" }));
    const box = within(screen.getByRole("dialog", { name: "Give this payment back?" }));
    for (const text of ["₦17,720", "₦17,670 arrived.", "Another amount arrived than was asked for."]) expect(box.getByText(text)).toBeTruthy();
    const back = box.getByRole<HTMLButtonElement>("button", { name: "Give it back" });
    fill(" No ");
    expect(back.disabled).toBe(true);
    fill(" ₦50 too little ");
    rows = [payment({})];
    fireEvent.click(back);
    fireEvent.click(back);
    expect((await screen.findByText("Everything that arrived for payment YC-2 goes back to whoever paid it.")).getAttribute("role")).toBe("status");
    expect(api.admin.resolvePayment.mock.calls).toEqual([["p2", "refund", "₦50 too little"]]);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(references()).toEqual(["YC-1"]);
  });

  it("is not said to go back when somebody gave it back on the provider's own pages long ago", async () => {
    show();
    fireEvent.click(await (await row("YC-2")).findByRole("button", { name: "Give it back" }));
    fill("Ngozi gave it back there");
    api.admin.resolvePayment.mockResolvedValueOnce({ ...FLAGGED, status: "failed", failure_reason: "It went back on the payment provider's own pages" });
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Give it back" }));
    expect((await screen.findByText("Payment YC-2: It went back on the payment provider's own pages. Nothing was sent again.")).getAttribute("role")).toBe("status");
    expect(screen.queryByText(/goes back to whoever paid it/)).toBeNull();
  });

  it("counts as paid only when the server agrees, and its words are shown when it does not", async () => {
    show();
    fireEvent.click(await (await row("YC-2")).findByRole("button", { name: "Take it as paid" }));
    const box = within(screen.getByRole("dialog", { name: "Take this payment as paid?" }));
    fill("The customer says it is right");
    const accept = box.getByRole("button", { name: "Take it as paid" });
    const words = "₦17,670 arrived, and ₦17,720 was to be paid. Give it back: the customer can pay again";
    api.admin.resolvePayment.mockRejectedValueOnce(new ApiError(422, "validation_failed", words));
    fireEvent.click(accept);
    expect(await box.findByText(words)).toBeTruthy();
    const none = "The payment provider has no money for this payment, so there is nothing to decide";
    api.admin.resolvePayment.mockRejectedValueOnce(new ApiError(409, "still_running", none));
    fireEvent.click(accept);
    expect((await box.findByText(none)).getAttribute("role")).toBe("alert");
    expect(box.queryByText("Something went wrong")).toBeNull();
    api.admin.resolvePayment.mockResolvedValueOnce(payment({ id: "p2", reference: "YC-2" }));
    fireEvent.click(accept);
    expect(await screen.findByText("Payment YC-2 counts as paid.")).toBeTruthy();
    expect(api.admin.resolvePayment).toHaveBeenLastCalledWith("p2", "accept", "The customer says it is right");
  });

  it("says what went wrong also when the dialog was closed meanwhile", async () => {
    show();
    fireEvent.click(await (await row("YC-2")).findByRole("button", { name: "Give it back" }));
    fill("Too little");
    let refuse: (error: Error) => void = () => undefined;
    api.admin.resolvePayment.mockImplementationOnce(() => new Promise((_, fail) => { refuse = fail; }));
    const box = within(screen.getByRole("dialog"));
    fireEvent.click(box.getByRole("button", { name: "Give it back" }));
    fireEvent.click(box.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(api.admin.resolvePayment).toHaveBeenCalled());
    await act(async () => refuse(new ApiError(422, "validation_failed", "Somebody else has just decided about this payment")));
    expect(await screen.findByText("Payment YC-2: Somebody else has just decided about this payment")).toBeTruthy();
  });

  it("is only shown to a role that may not decide", async () => {
    permissions = ["payments:read"];
    show();
    await row("YC-2");
    await act(() => new Promise((done) => setTimeout(done, 20)));
    expect(screen.queryAllByRole("button")).toEqual([]);
  });
});
