import { ApiError, type RefundLine, type RefundProposal } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState, type ComponentProps } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useStep } from "@/lib/step";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

type Reason = RefundProposal["reasons"][number];
const why = (code: string, label: string, about_items = false): Reason => ({ code, label, about_items });
const AFTERWARDS = [
  why("missing_item", "Something was missing", true), why("wrong_item", "The wrong thing came", true), why("quality", "Bad or spoiled", true),
  why("damaged", "Damaged on the way", true), why("late_delivery", "It came very late"), why("not_delivered", "It never arrived"), why("other", "Something else"),
];
const WHILE_OPEN = [
  why("customer_cancelled", "Cancelled before the shop accepted"), why("cancelled_after_accept", "Cancelled after the shop accepted"),
  why("no_rider", "No rider was found"), why("cancelled_after_preparation", "Cancelled after it was prepared"),
];
const plan = (reason_code: string, amount_kobo: number, over: Partial<RefundProposal["plan"]> = {}): RefundProposal["plan"] =>
  ({ reason_code, amount_kobo, parts: {}, lines: [], liability: "platform", auto: false, shop_kobo: 0, rider_kobo: 0, ...over });
const PAID = { food: 1_600_000, delivery: 80_000, service: 80_000, vat: 12_000 };
/** An order of ₦17,720: two plates of jollof (₦5,500 each) and two Chapmans (₦2,500 each), as the server answers. */
const COMPLETED: RefundProposal = {
  reason_code: "other", in_full: false, reasons: AFTERWARDS, paid: PAID, left: PAID, left_kobo: 1_772_000, plan: plan("other", 1_600_000, { parts: { food: 1_600_000 } }),
  lines: [
    { line: 0, name: "Party Jollof Rice", quantity: 2, left: 2, paid_kobo: 1_100_000 }, { line: 1, name: "Chapman", quantity: 2, left: 2, paid_kobo: 500_000 },
  ],
};
const EACH = [550_000, 250_000];
/** The answers of the rules, for the reason and the things that were asked about. */
function rules(code: string | undefined, lines: RefundLine[]): RefundProposal {
  if (now.in_full) {
    return { ...now, reason_code: code ?? now.reason_code, plan: plan(code ?? now.reason_code, now.left_kobo, {
      auto: true, parts: PAID, ...(code === "cancelled_after_preparation" ? { shop_kobo: 1_440_000, rider_kobo: 60_000 } : {}),
    }) };
  }
  if (code === "late_delivery") return { ...now, plan: plan(code, 86_000, { parts: { delivery: 80_000, vat: 6_000 } }) };
  if (now.reasons.find((r) => r.code === code)?.about_items) {
    const food = lines.length ? lines.reduce((sum, l) => sum + EACH[l.line]! * l.quantity, 0) : 1_600_000;
    return { ...now, plan: plan(code!, food, { parts: { food }, lines, liability: "restaurant" }) };
  }
  return { ...now, plan: plan(code ?? "other", 1_600_000, { parts: { food: 1_600_000 } }) };
}
let now: RefundProposal = COMPLETED;
const OPERATIONS = ["refunds:request", "orders:intervene"];
let permissions = OPERATIONS;
const api = {
  me: { get: vi.fn(async () => ({ permissions })) },
  admin: { refundProposal: vi.fn(async (_id: string, code?: string, lines: RefundLine[] = []) => rules(code, lines)) },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));

const { RefundDialog } = await import("./refund-dialog");
type Props = ComponentProps<typeof RefundDialog>;
const sent = vi.fn(async (_wish: Parameters<Props["send"]["run"]>[0]) => ({}));

function Page(props: Partial<Props>) {
  const [open, setOpen] = useState(false);
  const send = useStep(sent, () => setOpen(false));
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>Refund</button>
      {open && (
        <RefundDialog orderId="o1" title="Refund the customer" action="Ask for it" words={{ label: "Reason" }} {...props}
          send={send} onClose={() => setOpen(false)} />
      )}
    </>
  );
}
async function show(props: Partial<Props> = {}) {
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><Page {...props} /></QueryClientProvider>);
  const opener = screen.getByRole("button", { name: "Refund" });
  opener.focus();
  fireEvent.click(opener);
  await screen.findByLabelText("What happened?");
}
const field = (label: string) => screen.getByLabelText<HTMLInputElement>(label);
const fill = (label: string, value: string) => fireEvent.change(field(label), { target: { value } });
const pick = (code: string) => fill("What happened?", code);
const button = (name = "Ask for it") => screen.getByRole<HTMLButtonElement>("button", { name });
const asked = () => api.admin.refundProposal.mock.calls.map(([, code, lines = []]) => [code ?? "", ...lines.map((l) => `${l.line}:${l.quantity}`)].join(" "));

beforeEach(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
  now = COMPLETED;
  permissions = OPERATIONS;
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });
/** Opens it for an order that nobody can ask money back for now: the words are all there is, and one way out. */
async function refused(words: string) {
  render(<QueryClientProvider client={new QueryClient()}><Page /></QueryClientProvider>);
  fireEvent.click(button("Refund"));
  expect(await screen.findByText(words)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Ask for it" })).toBeNull();
  expect([screen.queryByRole("textbox"), screen.queryByRole("combobox")]).toEqual([null, null]);
  fireEvent.click(screen.getAllByRole("button", { name: "Close" }).at(-1)!);
  expect(screen.queryByRole("dialog")).toBeNull();
}

describe("money back for an order that the customer has", () => {
  it("is what the rules say for the reason and the ticked things, asked again after every change", async () => {
    await show();
    expect(screen.getByRole("dialog", { name: "Refund the customer" })).toBeTruthy();
    expect(field("What happened?").value).toBe(""); // nobody can guess it
    expect(screen.queryByLabelText("Amount (₦)")).toBeNull();
    fill("Reason", " Photo shows one plate ");
    expect(button().disabled).toBe(true);

    pick("missing_item");
    expect(screen.getByRole("group", { name: "Which things?" }).textContent).toContain("2 × Party Jollof Rice ₦11,000");
    expect(screen.queryByLabelText("Amount (₦)")).toBeNull(); // not for all of the food by mistake
    expect(button().disabled).toBe(true);
    fireEvent.click(screen.getByRole("checkbox", { name: /Party Jollof Rice/ }));
    expect((await screen.findByLabelText<HTMLInputElement>("Amount (₦)")).value).toBe("5500");
    expect(field("Who bears it").value).toBe("restaurant");
    expect(screen.getByText("Items ₦5,500")).toBeTruthy();
    expect(screen.getByText("This is what the refund rules say. At most ₦17,720 can go back.")).toBeTruthy();

    fill("How many of Party Jollof Rice", "2");
    await waitFor(() => expect(field("Amount (₦)").value).toBe("11000"));
    fireEvent.click(screen.getByRole("checkbox", { name: /Chapman/ }));
    await waitFor(() => expect(field("Amount (₦)").value).toBe("13500"));
    fireEvent.click(screen.getByRole("checkbox", { name: /Party Jollof Rice/ }));
    await waitFor(() => expect(field("Amount (₦)").value).toBe("2500"));
    expect(asked()).toEqual(["", "missing_item 0:1", "missing_item 0:2", "missing_item 0:2 1:1", "missing_item 1:1"]);

    fireEvent.click(button());
    fireEvent.click(button());
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(sent.mock.calls).toEqual([[{
      words: "Photo shows one plate", reason_code: "missing_item", liability: "restaurant", lines: [{ line: 1, quantity: 1 }], refund_amount_kobo: 250_000,
    }]]);
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Refund" }));
  });

  it("can be another amount, and borne by somebody else, until the reason changes", async () => {
    await show();
    fill("Reason", "Cold food");
    pick("late_delivery");
    expect((await screen.findByLabelText<HTMLInputElement>("Amount (₦)")).value).toBe("860");
    expect(screen.queryByRole("group", { name: "Which things?" })).toBeNull();
    expect(screen.getByText("Delivery ₦800 · VAT ₦60")).toBeTruthy();

    fill("Amount (₦)", "1500.50");
    expect(screen.getByText("The refund rules say ₦860.")).toBeTruthy();
    expect(screen.queryByText("Delivery ₦800 · VAT ₦60")).toBeNull(); // only true for the amount of the rules
    fill("Who bears it", "restaurant");
    expect(screen.getByText("The refund rules say: Yummy Chops.")).toBeTruthy();
    for (const [amount, problem] of [["17720.01", "At most ₦17,720 can still go back"], ["0", "Enter an amount"], ["", "Enter an amount"]] as const) {
      fill("Amount (₦)", amount);
      expect(screen.getByRole("alert").textContent).toBe(problem);
      expect(button().disabled).toBe(true);
    }
    pick("other");
    await waitFor(() => expect(field("Amount (₦)").value).toBe("16000"));
    expect(field("Who bears it").value).toBe("platform");

    fill("Amount (₦)", "1500.50");
    fill("Who bears it", "restaurant");
    fireEvent.click(button());
    await waitFor(() => expect(sent).toHaveBeenCalledWith({ words: "Cold food", reason_code: "other", liability: "restaurant", lines: [], refund_amount_kobo: 150_050 }));
  });

  it("can't be sent while the rules are asked again, nor when they could not be asked", async () => {
    await show();
    fill("Reason", "Cold food");
    let answer: (proposal: RefundProposal) => void = () => undefined;
    api.admin.refundProposal.mockImplementationOnce(() => new Promise((done) => { answer = done; }));
    pick("late_delivery");
    expect(button().disabled).toBe(true);
    await act(async () => answer(rules("late_delivery", [])));
    await waitFor(() => expect(button().disabled).toBe(false));

    api.admin.refundProposal.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    pick("other");
    expect(await screen.findByText("We couldn't reach Yummy Chops.")).toBeTruthy();
    expect(button().disabled).toBe(true);
    fireEvent.click(button("Try again"));
    await waitFor(() => expect(field("Amount (₦)").value).toBe("16000"));
    expect(field("Reason").value).toBe("Cold food");
    expect(button().disabled).toBe(false);
  });

  it("starts with what the customer wrote about, without what was given back meanwhile", async () => {
    now = { ...COMPLETED, lines: [{ ...COMPLETED.lines[0]!, left: 1 }, { ...COMPLETED.lines[1]!, left: 0 }] };
    await show({ startWith: { reason_code: "missing_item", lines: [{ line: 0, quantity: 2 }, { line: 1, quantity: 1 }, { line: 7, quantity: 1 }] } });
    expect((await screen.findByLabelText<HTMLInputElement>("Amount (₦)")).value).toBe("5500");
    expect(asked()).toEqual(["", "missing_item 0:1"]);
    expect(screen.getByText("1 can still be refunded")).toBeTruthy();
    expect(screen.queryByLabelText("How many of Party Jollof Rice")).toBeNull(); // there is only one left
    const chapman = screen.getByRole<HTMLInputElement>("checkbox", { name: /Chapman.*Refunded already/ });
    expect([chapman.checked, chapman.disabled]).toEqual([false, true]);
  });

  it("does not ask which things when none is left, and lets the team choose the amount", async () => {
    now = { ...COMPLETED, left_kobo: 172_000, lines: COMPLETED.lines.map((l) => ({ ...l, left: 0 })) };
    api.admin.refundProposal.mockImplementation(async (_id, code) => ({ ...rules(code, []), plan: plan(code ?? "other", 0) }));
    await show();
    pick("quality");
    expect((await screen.findByLabelText<HTMLInputElement>("Amount (₦)")).value).toBe("0");
    expect(screen.queryByRole("group", { name: "Which things?" })).toBeNull();
    expect(screen.getByText("The refund rules give nothing back for this. You can enter an amount, at most ₦1,720.")).toBeTruthy();
    fill("Reason", "Spoiled");
    expect(button().disabled).toBe(true);
    fill("Amount (₦)", "1000");
    expect(button().disabled).toBe(false);
    api.admin.refundProposal.mockImplementation(async (_id, code, lines = []) => rules(code, lines));
  });

  it("says so when nothing is left to give back", async () => {
    now = { ...COMPLETED, left_kobo: 0 };
    await refused("Nothing is left to give back: all of it was refunded already, or a refund for it is waiting.");
  });

  it("says in the server's words why nobody can ask for money back now", async () => {
    now = { ...COMPLETED, left_kobo: 0, reasons: WHILE_OPEN, why_not: "This order ended before it was paid for. Money that comes in late goes back by itself." };
    await refused("This order ended before it was paid for. Money that comes in late goes back by itself.");
  });

  it("follows the order when it moved on: a reason that does not fit any more is chosen again", async () => {
    now = { ...COMPLETED, in_full: true, reason_code: "cancelled_after_accept", reasons: WHILE_OPEN };
    await show();
    await screen.findByText(/The order stops/);
    now = COMPLETED; // delivered and completed meanwhile
    api.admin.refundProposal.mockRejectedValueOnce(new ApiError(422, "validation_failed", "This reason does not fit the order now", { field: "reason_code" }));
    pick("no_rider");
    expect(await screen.findByText("This reason does not fit the order now")).toBeTruthy();
    fireEvent.click(button("Try again"));
    expect(await screen.findByRole("option", { name: "Choose what happened…" })).toBeTruthy();
    expect(field("What happened?").value).toBe("");
  });
});

describe("money back for an order that stops", () => {
  beforeEach(() => { now = { ...COMPLETED, in_full: true, reason_code: "cancelled_after_accept", reasons: WHILE_OPEN }; });

  it("is everything: there is no amount and nothing to tick", async () => {
    await show();
    expect(field("What happened?").value).toBe("cancelled_after_accept"); // what fits best
    expect((await screen.findByText(/The order stops/)).textContent).toBe("The order stops. Everything goes back to whoever paid it: ₦17,720.");
    expect(screen.getByText("Items ₦16,000 · Delivery ₦800 · Service fees ₦800 · VAT ₦120")).toBeTruthy();
    expect(screen.queryByLabelText("Amount (₦)")).toBeNull();
    expect(screen.queryByRole("group", { name: "Which things?" })).toBeNull();

    pick("cancelled_after_preparation");
    expect(await screen.findByText("The shop is paid ₦14,400 all the same.")).toBeTruthy();
    expect(screen.getByText("The rider is paid ₦600 all the same.")).toBeTruthy();
    fill("Who bears it", "restaurant");
    expect(screen.queryByText("The shop is paid ₦14,400 all the same.")).toBeNull(); // the shop pays for it now
    expect(screen.getByText("The rider is paid ₦600 all the same.")).toBeTruthy();
    fill("Reason", "The shop burnt it");
    fireEvent.click(button());
    await waitFor(() => expect(sent).toHaveBeenCalledWith({ words: "The shop burnt it", reason_code: "cancelled_after_preparation", liability: "restaurant" }));
  });

  it("is only for somebody who may stop an order: the others read it before they write an answer that the server refuses", async () => {
    permissions = ["refunds:request"];
    await refused("This order is not over yet. A refund would stop it, and only Operations can do that: pass it on to them.");
    cleanup();
    now = COMPLETED; // for one that the customer has, they can
    await show();
    pick("late_delivery");
    expect((await screen.findByLabelText<HTMLInputElement>("Amount (₦)")).value).toBe("860");
  });

  it("can stop an order whose money the customer's bank took back already", async () => {
    now = { ...now, left_kobo: 0 };
    await show();
    expect((await screen.findByText(/The order stops/)).textContent).toBe("The order stops. Nothing is left to give back.");
    fill("Reason", "The bank has it");
    fireEvent.click(button());
    await waitFor(() => expect(sent).toHaveBeenCalledWith({ words: "The bank has it", reason_code: "cancelled_after_accept", liability: "platform" }));
  });

  it("has no shop to pay for a package", async () => {
    now = { ...now, lines: [] };
    await show({ noShop: true });
    await screen.findByText(/The order stops/);
    expect(screen.queryByLabelText("Who bears it")).toBeNull();
    fill("Reason", "The sender changed their mind");
    fireEvent.click(button());
    await waitFor(() => expect(sent).toHaveBeenCalledWith({ words: "The sender changed their mind", reason_code: "cancelled_after_accept" }));
  });
});

describe("the dialog of a refund", () => {
  it("shows what the server says to it and keeps what was typed", async () => {
    await show({ words: { label: "Answer to the customer", hint: "They read this.", least: 5, most: 2_000 }, children: <p>More fields</p> });
    expect(screen.getByText("They read this.")).toBeTruthy();
    expect(screen.getByText("More fields")).toBeTruthy();
    expect(field("Answer to the customer").maxLength).toBe(2_000);
    pick("late_delivery");
    await screen.findByLabelText("Amount (₦)");
    fill("Answer to the customer", "Oops");
    expect(button().disabled).toBe(true);
    fill("Answer to the customer", "Sorry!");
    sent.mockRejectedValueOnce(new ApiError(409, "conflict", "This order has just changed. Please look at it again"));
    fireEvent.click(button());
    expect(await screen.findByText("This order has just changed. Please look at it again")).toBeTruthy();
    expect(field("Answer to the customer").value).toBe("Sorry!");
  });

  it("can be asked for again when the order could not be read", async () => {
    api.admin.refundProposal.mockRejectedValueOnce(new ApiError(503, "unavailable", "The server is busy"));
    render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><Page /></QueryClientProvider>);
    fireEvent.click(button("Refund"));
    expect(await screen.findByText("The server is busy")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Ask for it" })).toBeNull();
    fireEvent.click(button("Try again"));
    expect(await screen.findByLabelText("What happened?")).toBeTruthy();
  });
});
