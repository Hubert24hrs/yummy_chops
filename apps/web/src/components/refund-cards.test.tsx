import { ApiError, type BankDetails, type CustomerRefund } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = {
  banks: vi.fn(async (): Promise<object[]> => []),
  orders: { refunds: vi.fn(async (_id: string): Promise<object[]> => []), refundBankDetails: vi.fn(async (_id: string, _refund: string, _account: BankDetails): Promise<object> => ({})) },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));
const { RefundCards } = await import("./refund-cards");

const parts = { food: 1_600_000, delivery: 80_000, service: 80_000, vat: 12_000 };
const refund = (over: Partial<CustomerRefund>): CustomerRefund => ({
  id: "r1", amount_kobo: 1_772_000, status: "on_the_way", destination: "the card you paid with", parts, requested_at: "2026-12-25T17:45:46Z", completed_at: null,
  text: "Sent on 25 December. It goes back to the card you paid with. Your bank can take up to 10 working days to show it.", ...over,
});
const incomplete = refund({ status: "needs_details", text: "The bank could not tell which account you paid from. Add your bank account, and we send it there." });
const paidBack = refund({ status: "paid_back", text: "Paid back on 25 December to your account at Access Bank ••••6789. Your bank can take up to 10 working days to show it." });
const BANKS = [
  { code: "044", name: "Access Bank" }, { code: "058", name: "Guaranty Trust Bank", also: ["GTB", "GTBank"] }, { code: "011", name: "First Bank of Nigeria" },
  { code: "033", name: "United Bank For Africa" }, { code: "057", name: "Zenith Bank" }, { code: "999992", name: "OPay" },
];
const offline = new ApiError(0, "network_error", "We couldn't reach Yummy Chops. Check your connection and try again.");

async function show({ expected = true, late = false }: { expected?: boolean; late?: boolean } = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const page = (news: object) => <QueryClientProvider client={qc}><RefundCards orderId="o1" expected={expected} late={late} news={news} /></QueryClientProvider>;
  let view!: ReturnType<typeof render>;
  await act(async () => { view = render(page({ status: "refund_pending" })); });
  /** The order has changed. */
  return { changed: () => act(async () => view.rerender(page({ status: "refunded" }))) };
}
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const pressTwice = (el: HTMLElement) => act(() => { el.click(); el.click(); });
const banks = () => within(screen.getByRole("list", { name: "Banks" })).getAllByRole("button").map((b) => b.textContent);
const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

beforeEach(() => { api.banks.mockImplementation(async () => BANKS); });
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.resetAllMocks();
  api.orders.refunds.mockImplementation(async () => []);
});

describe("the refunds of an order", () => {
  it("one card each: how much, the server's words, and how far it is", async () => {
    api.orders.refunds.mockResolvedValue([
      refund({}), refund({ id: "r2", amount_kobo: 210_750, status: "reviewing", text: "We are checking this refund, and tell you as soon as it is decided." }),
      refund({ id: "r3", amount_kobo: 50_000, status: "declined", text: "We looked into it and could not approve this refund. Message us from Help if you have questions." }),
    ]);
    await show();
    expect((await screen.findAllByRole("heading", { level: 2 })).map((h) => h.textContent)).toEqual(["Refund of ₦17,720", "Refund of ₦2,107.50", "Refund of ₦500"]);
    expect(screen.getByText(/^Sent on 25 December\. It goes back to the card you paid with\./)).toBeTruthy();
    expect(["On its way", "Being checked", "Not approved"].every((mark) => screen.getByText(mark))).toBe(true);
    expect(screen.queryByRole("button")).toBeNull(); // nothing to do for the customer
    expect(document.body.textContent!.match(/days/g)).toHaveLength(1); // the server's own sentence, and no promise next to it
  });

  it("are read again when the order has changed", async () => {
    const { changed } = await show();
    expect(screen.queryByRole("heading")).toBeNull();
    api.orders.refunds.mockResolvedValue([refund({})]);
    await changed();
    expect(await screen.findByRole("heading", { name: "Refund of ₦17,720" })).toBeTruthy();
    expect(api.orders.refunds).toHaveBeenCalledTimes(2);
  });

  it("says so when they can't be read, but only when money should come back", async () => {
    api.orders.refunds.mockRejectedValue(offline);
    await show();
    expect(await screen.findByText(offline.message)).toBeTruthy();
    api.orders.refunds.mockResolvedValue([refund({})]);
    fireEvent.click(button("Try again"));
    expect(await screen.findByRole("heading", { name: "Refund of ₦17,720" })).toBeTruthy();
    cleanup();

    api.orders.refunds.mockRejectedValue(offline);
    await show({ expected: false });
    await waitFor(() => expect(api.orders.refunds).toHaveBeenCalledTimes(3));
    expect(document.body.textContent).toBe("");
  });

  it("somebody in a group who paid nothing has none", async () => {
    api.orders.refunds.mockRejectedValue(new ApiError(404, "not_found", "Order not found"));
    await show();
    await waitFor(() => expect(document.querySelector(".gm-skeleton")).toBeNull());
    expect(document.body.textContent).toBe("");
  });

  it("money that came too late is looked for again for half a minute, and not for ever", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const wait = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
    await show({ expected: false, late: true });
    expect(api.orders.refunds).toHaveBeenCalledTimes(1);
    await wait(6_000);
    expect(api.orders.refunds).toHaveBeenCalledTimes(2);
    await wait(60_000);
    const asked = api.orders.refunds.mock.calls.length;
    expect(asked).toBeLessThan(9);
    await wait(60_000);
    expect(api.orders.refunds).toHaveBeenCalledTimes(asked);
    cleanup();

    vi.clearAllMocks();
    api.orders.refunds.mockRejectedValue(new ApiError(404, "not_found", "Order not found")); // nothing was paid at all
    await show({ expected: false, late: true });
    await wait(60_000);
    expect(api.orders.refunds).toHaveBeenCalledTimes(1);
  });

  it("a state from later has no mark, and still shows its words", async () => {
    api.orders.refunds.mockResolvedValue([refund({ status: "waiting_for_the_bank" as never, text: "Your bank is looking for it." })]);
    await show();
    expect(await screen.findByText("Your bank is looking for it.")).toBeTruthy();
  });
});

describe("where the bank could not send it", () => {
  const open = async () => {
    api.orders.refunds.mockResolvedValue([incomplete]);
    await show();
    fireEvent.click(await screen.findByRole("button", { name: "Add bank details" }));
    await screen.findByRole("list", { name: "Banks" });
  };
  const checked = { bank_name: "Access Bank", account_name: "ADA TEST OBI", sent: false };

  it("asks for the bank and the number, shows whose account it is, and sends it only after a yes", async () => {
    await open();
    expect(screen.getByRole("dialog", { name: "Where should we send it?" })).toBeTruthy();
    fireEvent.click(button("Check the account"));
    expect(screen.getByText("Choose your bank")).toBeTruthy();
    expect(screen.getByText("Enter the 10 digits of your account number")).toBeTruthy();
    expect(api.orders.refundBankDetails).not.toHaveBeenCalled();

    expect(banks()).toHaveLength(6);
    type("Bank", "bank trust");
    expect(banks()).toEqual(["Guaranty Trust Bank"]);
    type("Bank", "gtb"); // as people say it
    expect(banks()).toEqual(["Guaranty Trust Bank"]);
    type("Bank", "piggy");
    expect(screen.getByText("No bank with this name. Try its full name.")).toBeTruthy();
    type("Bank", "acc");
    fireEvent.click(button("Access Bank"));
    expect(screen.queryByRole("list", { name: "Banks" })).toBeNull();
    expect(document.activeElement).toBe(screen.getByLabelText("Account number"));
    type("Account number", "0123 456 789 000");
    expect(screen.getByLabelText<HTMLInputElement>("Account number").value).toBe("0123456789");

    api.orders.refundBankDetails.mockResolvedValueOnce(checked);
    pressTwice(button("Check the account"));
    const question = within(await screen.findByRole("dialog", { name: "Is this your account?" }));
    expect(question.getByText("ADA TEST OBI")).toBeTruthy();
    expect(question.getByText("0123456789")).toBeTruthy();
    expect(question.getByText(/^We send/).textContent).toBe("We send ₦17,720 to this account.");
    expect(document.activeElement!.textContent).toBe("ADA TEST OBIAccess Bank0123456789"); // a screen reader reads whose it is
    expect(api.orders.refundBankDetails.mock.calls).toEqual([["o1", "r1", { bank_code: "044", account_number: "0123456789" }]]);

    api.orders.refunds.mockResolvedValue([paidBack]);
    api.orders.refundBankDetails.mockResolvedValueOnce({ ...checked, sent: true, refund: paidBack });
    pressTwice(button("Yes, send it there"));
    expect(await screen.findByText(paidBack.text)).toBeTruthy();
    expect(screen.getByText("Sent").getAttribute("role")).toBe("status");
    expect(api.orders.refundBankDetails.mock.calls.slice(1)).toEqual([["o1", "r1", { bank_code: "044", account_number: "0123456789", confirm: true }]]);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
    expect(JSON.stringify({ ...window.localStorage, ...window.sessionStorage })).not.toContain("0123456789");
  });

  it("another account is checked anew before anything is sent", async () => {
    await open();
    fireEvent.click(button("Access Bank"));
    type("Account number", "0123456789");
    api.orders.refundBankDetails.mockResolvedValueOnce(checked);
    fireEvent.click(button("Check the account"));
    fireEvent.click(await screen.findByRole("button", { name: "No, change it" }));
    expect(screen.getByLabelText<HTMLInputElement>("Account number").value).toBe("0123456789"); // what was typed is still there
    fireEvent.click(button("Change the bank"));
    fireEvent.click(button("OPay"));
    type("Account number", "9876543210");
    api.orders.refundBankDetails.mockResolvedValueOnce({ bank_name: "OPay", account_name: "ADA T OBI", sent: false });
    fireEvent.click(button("Check the account"));
    expect(await screen.findByText("ADA T OBI")).toBeTruthy();
    expect(api.orders.refundBankDetails).toHaveBeenLastCalledWith("o1", "r1", { bank_code: "999992", account_number: "9876543210" });
  });

  it("shows why the bank did not know the account, and why it was not sent", async () => {
    await open();
    fireEvent.click(button("Access Bank"));
    type("Account number", "1111111111");
    const unknown = "The bank did not recognise that account. Check the number and the bank.";
    api.orders.refundBankDetails.mockRejectedValueOnce(new ApiError(422, "validation_failed", unknown));
    fireEvent.click(button("Check the account"));
    expect(await screen.findByText(unknown)).toBeTruthy();
    expect(screen.getByRole("dialog", { name: "Where should we send it?" })).toBeTruthy();

    api.orders.refundBankDetails.mockResolvedValueOnce(checked);
    fireEvent.click(button("Check the account"));
    const yes = await screen.findByRole("button", { name: "Yes, send it there" });
    expect(screen.queryByText(unknown)).toBeNull();
    api.orders.refundBankDetails.mockRejectedValueOnce(offline);
    fireEvent.click(yes);
    expect(await screen.findByText(offline.message)).toBeTruthy();
    expect(button("Yes, send it there").hasAttribute("disabled")).toBe(false);
  });

  it("says so when it was settled somewhere else meanwhile", async () => {
    await open();
    fireEvent.click(button("Access Bank"));
    type("Account number", "0123456789");
    api.orders.refunds.mockResolvedValue([paidBack]);
    api.orders.refundBankDetails.mockRejectedValueOnce(new ApiError(422, "validation_failed", "This refund does not need bank details"));
    fireEvent.click(button("Check the account"));
    expect(await screen.findByText(paidBack.text)).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByText("This refund does not need bank details")).toBeTruthy();
  });

  it("the list of banks can be loaded again", async () => {
    api.orders.refunds.mockResolvedValue([incomplete]);
    api.banks.mockRejectedValueOnce(offline);
    await show();
    fireEvent.click(await screen.findByRole("button", { name: "Add bank details" }));
    expect(await screen.findByText(offline.message)).toBeTruthy();
    fireEvent.click(button("Try again"));
    expect(await screen.findByRole("button", { name: "Zenith Bank" })).toBeTruthy();
  });
});
