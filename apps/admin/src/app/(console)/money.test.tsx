import { ApiError, type GrowthConfig } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

const PRICING = {
  version: 7, default_commission_bps: 1500, service_fee_bps: 500, vat_bps: 750, service_fee_min_kobo: 10_000, service_fee_max_kobo: 100_000,
  small_order_threshold_kobo: 200_000, small_order_fee_kobo: 30_000, zones: [],
  delivery: { base_kobo: 50_000, per_km_kobo: 15_000, min_kobo: 60_000, max_kobo: 400_000, road_factor: "1.35" },
  rider_pay: { base_kobo: 40_000, per_km_kobo: 10_000, min_kobo: 50_000 },
  plus: {
    enabled: true, price_kobo: 150_000, period_days: 30, free_delivery_min_subtotal_kobo: 500_000, service_fee_discount_bps: 5_000,
    verticals: ["food"], points_multiplier: 2, reminder_hours: 24,
  },
  parcel: {
    base_by_size_kobo: { small: 100_000, medium: 150_000, large: 250_000 }, per_km_kobo: 15_000, min_kobo: 100_000, max_kobo: 1_500_000,
    service_fee_kobo: 10_000, rider_bonus_by_size_kobo: { small: 0, medium: 20_000, large: 50_000 },
  },
};
const GROWTH: GrowthConfig = {
  version: 3, points_enabled: true, points_per_100_naira: 1, point_value_kobo: 100, redeem_step_points: 500, redeem_min_subtotal_kobo: 200_000, redeem_valid_days: 30,
  referrals_enabled: true, referee_reward_kobo: 100_000, referee_min_subtotal_kobo: 300_000, referrer_reward_kobo: 100_000, referrer_monthly_cap: 10, referral_valid_days: 30,
  group_orders_enabled: true, group_max_members: 10, group_open_hours: 24,
};
const STATEMENT = {
  id: "st1", restaurant_id: "r1", restaurant_name: "Ofada Hub", period_start: "2026-12-10T23:00:00Z", period_end: "2026-12-17T23:00:00Z",
  orders_count: 3, net_kobo: 900_000, payable_kobo: 900_000 as number | null, status: "pending", payout_reference: null as string | null,
  bank: { bank_name: "Zenith Bank", account_name: "OFADA HUB LTD", account_last4: "6789" },
};
let permissions: string[] = [];
const api = {
  me: { get: vi.fn(async () => ({ permissions })) },
  admin: {
    overview: vi.fn(async () => ({
      as_of: "2026-11-24T10:00:00Z", orders_today: 0, orders_by_status: {}, gmv_today_kobo: 0, platform_revenue_today_kobo: 0, active_orders: 0,
      stuck_orders: [], riders_online: 0, riders_busy: 0, pending_applications: 0, open_tickets: 0, pending_refunds: 0, failed_refunds: 2, flagged_payments: 0,
    })),
    analytics: vi.fn(async () => ({ series: [], forecast_next_7_days_orders: 0, gross_sales_kobo: 0, commission_kobo: 0, average_order_kobo: 0 })),
    carrierBalances: vi.fn(async () => ({
      carriers: [{ carrier_id: "car1", name: "ABC Transport", owed_kobo: 500_000 }, { carrier_id: "car2", name: "Peace Mass", owed_kobo: 250_000 }],
      total_owed_kobo: 750_000,
    })),
    carrierPayout: vi.fn(async (_id: string, _amount: number, _ref: string, _key: string) => ({})),
    ledger: vi.fn(async () => ({ trial_balance: { debits_kobo: 0, credits_kobo: 0 }, accounts: [] as { account: string; balance_kobo: number }[] })),
    settlements: vi.fn(async () => [STATEMENT]),
    generateSettlements: vi.fn(async (_to: string): Promise<object[]> => []),
    markSettlementPaid: vi.fn(async (_id: string, _ref: string, _amount?: number) => ({})),
    settlementCameBack: vi.fn(async (_id: string, _note: string, _reference: string | null) => ({})),
    payoutCameBack: vi.fn(async (_id: string, _note: string) => ({})),
    payouts: vi.fn(async (_status?: string): Promise<object[]> => [
      {
        id: "rp1", rider_id: "rider-1", rider_name: "Chidi Okafor", rider_phone: "+2348055555555", amount_kobo: 100_000, status: "requested",
        bank_name: "Zenith Bank", account_number: "0123456789", account_name: "CHIDI E OKAFOR", requested_at: "2026-11-24T10:00:00Z",
      },
    ]),
    decidePayout: vi.fn(async (_id: string, _approve: boolean, _ref?: string) => ({})),
    pricing: vi.fn(async () => PRICING),
    operationsConfig: vi.fn(async () => ({ version: 1, defaults: {} })), // an answer that says nothing: the page still works
    flags: vi.fn(async () => ({
      pharmacies: { key: "pharmacies", name: "Pharmacies", enabled: false, description: "Customers can see pharmacies and order from them." },
    })),
    setFlag: vi.fn(async (_key: string, _on: boolean) => ({})),
    updatePricing: vi.fn(async (_cfg: object) => PRICING),
    growth: vi.fn(async () => ({
      plus: { active_members: 12, ending_in_7_days: 3, revenue_kobo: 1_800_000, plan: {} },
      rewards: {
        points_outstanding: 0, points_outstanding_value_kobo: 0, customers_with_points: 0, referred_customers: 0, referrals_rewarded: 0, vouchers: {},
      },
    })),
    growthConfig: vi.fn(async () => GROWTH),
    saveGrowthConfig: vi.fn(async (_cfg: object) => GROWTH),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));
const query = { value: "" };
vi.mock("next/navigation", () => ({
  usePathname: () => "/",
  useRouter: () => ({ replace: (href: string) => { query.value = href.split("?")[1] ?? ""; } }),
  useSearchParams: () => new URLSearchParams(query.value),
}));
vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: ReactNode }) => <a href={href}>{children}</a>,
}));

const { default: CarriersPage } = await import("./carriers/page");
const { default: FinancePage } = await import("./finance/page");
const { default: ConfigPage } = await import("./config/page");
const { default: GrowthPage } = await import("./growth/page");
const { default: OverviewPage } = await import("./page");

function show(page: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(<QueryClientProvider client={qc}><Suspense fallback={<p>Loading</p>}>{page}</Suspense></QueryClientProvider>);
  return qc;
}
const down = (words: string) => new ApiError(503, "unavailable", words);
const button = (name: string | RegExp) => screen.getByRole<HTMLButtonElement>("button", { name });
/** The open dialog, by its title. */
const dialog = (name: string) => within(screen.getByRole("dialog", { name }));
const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const REFERENCE = "Reference of the bank transfer";
const settle = () => new Promise((done) => setTimeout(done, 30));
/** Whether somebody can change this field: a switched off group switches off all that is in it. */
const locked = (field: HTMLElement) => (field as HTMLInputElement).disabled || !!field.closest("fieldset[disabled]");

beforeEach(() => {
  permissions = ["config:write", "flags:write"];
  // jsdom has no dialogs of its own
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  query.value = "";
});

describe("money actions in the Command Centre", () => {
  it("the overview points at refunds that failed or need attention", async () => {
    show(<OverviewPage />);
    const line = within(await screen.findByText(/2 refunds did not go through: the customers are still waiting for them/));
    expect(line.getByRole("link", { name: "failed" }).getAttribute("href")).toBe("/refunds?status=failed");
    expect(line.getByRole("link", { name: "needs attention" }).getAttribute("href")).toBe("/refunds?status=needs_attention");
    expect(screen.queryByText("No payment and no refund went wrong.")).toBeNull();
  });

  it("shows what each transport company is owed and the total, and says so when it cannot be read", async () => {
    show(<CarriersPage />);
    const row = within((await screen.findByText("ABC Transport")).closest("tr")!);
    expect(row.getByText("₦5,000")).toBeTruthy();
    expect(screen.getByText("₦7,500")).toBeTruthy();
    cleanup();

    api.admin.carrierBalances.mockResolvedValueOnce({ carriers: [], total_owed_kobo: 0 });
    show(<CarriersPage />);
    expect(await screen.findByText("Nothing owed to carriers")).toBeTruthy();
    cleanup();

    api.admin.carrierBalances.mockRejectedValueOnce(new ApiError(503, "error", "The ledger is not available"));
    show(<CarriersPage />);
    expect(await screen.findByText("The ledger is not available")).toBeTruthy();
    expect(screen.queryByText("Nothing owed to carriers")).toBeNull();
  });

  it("keeps what the carriers are owed when a later look fails, and reads it again after a refusal", async () => {
    const qc = show(<CarriersPage />);
    expect(await screen.findByText("₦7,500")).toBeTruthy();
    api.admin.carrierBalances.mockRejectedValueOnce(down("Not now"));
    await act(() => qc.refetchQueries({ queryKey: ["carrier-balances"] }));
    expect((await screen.findByRole("status")).textContent).toBe("This list can't be checked right now. Trying again…");
    expect(screen.getByText("₦7,500")).toBeTruthy();

    // A colleague has recorded this transfer already.
    api.admin.carrierPayout.mockRejectedValueOnce(new ApiError(422, "validation_failed", "That is more than we owe this carrier"));
    api.admin.carrierBalances.mockResolvedValueOnce({ carriers: [{ carrier_id: "car2", name: "Peace Mass", owed_kobo: 250_000 }], total_owed_kobo: 250_000 });
    fireEvent.click(button("Record payout: ABC Transport"));
    const box = dialog("What did you pay ABC Transport?");
    expect(screen.getByLabelText<HTMLInputElement>("Amount paid (₦)").value).toBe("5000"); // what we owe them
    type(REFERENCE, "TRF-0001");
    fireEvent.click(box.getByRole("button", { name: "Record payout" }));
    expect(await box.findByText("That is more than we owe this carrier")).toBeTruthy();
    expect(screen.queryByText("ABC Transport")).toBeNull();
  });

  it("a carrier payout sent again after a network error is the same request, so it is recorded once", async () => {
    show(<CarriersPage />);
    const record = await screen.findByRole("button", { name: "Record payout: ABC Transport" });
    const inside = (name: string) => dialog("What did you pay ABC Transport?").getByRole<HTMLButtonElement>("button", { name });
    fireEvent.click(record);
    type(REFERENCE, "TRF");
    expect(inside("Record payout").disabled).toBe(true); // too short to find the transfer again
    type(REFERENCE, "TRF-0001");
    type("Amount paid (₦)", "");
    expect([inside("Record payout").disabled, screen.getByRole("alert").textContent]).toEqual([true, "Enter an amount"]);
    fireEvent.click(inside("Cancel"));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(api.admin.carrierPayout).not.toHaveBeenCalled();

    api.admin.carrierPayout.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops. Check your connection and try again."));
    fireEvent.click(record);
    type(REFERENCE, "TRF-0001");
    fireEvent.click(inside("Record payout"));
    expect(await screen.findByText(/We couldn't reach Yummy Chops/)).toBeTruthy();
    fireEvent.click(inside("Record payout"));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    fireEvent.click(record);
    type(REFERENCE, "TRF-0002");
    fireEvent.click(inside("Record payout"));
    await waitFor(() => expect(api.admin.carrierPayout).toHaveBeenCalledTimes(3));
    const [lost, again, other] = api.admin.carrierPayout.mock.calls;
    expect(lost!.slice(0, 3)).toEqual(["car1", 500_000, "TRF-0001"]);
    expect(again![3]).toBe(lost![3]); // the same key: the API records it once
    expect(other![3]).not.toBe(lost![3]); // another transfer is another request
  });

  it("rejecting a rider's withdrawal asks first, and a cancelled bank reference pays nothing", async () => {
    show(<FinancePage />);
    const row = within((await screen.findByText("Chidi Okafor")).closest("tr")!);
    // Everything needed to pay it: the bank, the number, and the name on the account to compare with the rider's.
    for (const shown of ["+2348055555555", "Zenith Bank", "0123456789", "CHIDI E OKAFOR"]) expect(row.getByText(shown)).toBeTruthy();
    fireEvent.click(row.getByRole("button", { name: "Reject: Chidi Okafor, ₦1,000" }));
    expect(dialog("Reject this withdrawal request?").getByText(/^Nothing is sent\. The ₦1,000 go back into the balance of Chidi Okafor/)).toBeTruthy();
    fireEvent.click(button("Cancel"));
    fireEvent.click(row.getByRole("button", { name: "Paid: Chidi Okafor, ₦1,000" }));
    expect(dialog("Is Chidi Okafor paid?").getByText(/^Only when you have sent/).textContent)
      .toBe("Only when you have sent ₦1,000 to Zenith Bank, 0123456789, CHIDI E OKAFOR. This does not send any money.");
    fireEvent.click(button("Cancel"));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(api.admin.decidePayout).not.toHaveBeenCalled();

    fireEvent.click(row.getByRole("button", { name: "Reject: Chidi Okafor, ₦1,000" }));
    fireEvent.click(button("Reject it"));
    await waitFor(() => expect(api.admin.decidePayout).toHaveBeenCalledWith("rp1", false, undefined));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("says what could not be read, and can ask for it again: never that nobody waits for money, or that the books are wrong", async () => {
    api.admin.ledger.mockRejectedValueOnce(down("The books are not there right now"));
    api.admin.settlements.mockRejectedValueOnce(down("The statements are not there right now"));
    api.admin.payouts.mockRejectedValueOnce(down("The withdrawals are not there right now"));
    show(<FinancePage />);
    for (const what of ["books", "statements", "withdrawals"]) expect(await screen.findByText(`The ${what} are not there right now`)).toBeTruthy();
    expect(screen.queryByText(/UNBALANCED|₦0|No statements yet|No pending withdrawals/)).toBeNull();
    for (const again of screen.getAllByRole("button", { name: "Try again" })) fireEvent.click(again);
    for (const shown of ["Balanced", "Ofada Hub", "Chidi Okafor"]) expect(await screen.findByText(shown)).toBeTruthy();
    expect(screen.queryByText(/not there right now/)).toBeNull();
    // Not only restaurants sell here.
    for (const word of ["Owed to shops", "Shop settlements", "Not paid yet"]) expect(screen.getByText(word)).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/restaurant/i);
  });

  it("reads who waits for money again every minute, and keeps the lists when that fails", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const pass = (seconds: number) => act(async () => { await vi.advanceTimersByTimeAsync(seconds * 1000); });
    try {
      show(<FinancePage />);
      expect(await screen.findByText("Chidi Okafor")).toBeTruthy();
      api.admin.payouts.mockRejectedValueOnce(down("Not now"));
      await pass(61);
      expect((await screen.findByRole("status")).textContent).toBe("This list can't be checked right now. Trying again…");
      expect(screen.getByText("Chidi Okafor")).toBeTruthy();
      api.admin.payouts.mockResolvedValueOnce([]); // a colleague has paid him: nobody may do it twice
      await pass(61);
      expect(await screen.findByText("No pending withdrawals")).toBeTruthy();
      expect(screen.queryByRole("status")).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("changes one thing at a time, and after a refusal shows what a colleague did meanwhile", async () => {
    show(<FinancePage />);
    const paid = await screen.findByRole<HTMLButtonElement>("button", { name: "Paid: Chidi Okafor, ₦1,000" });
    const reject = button("Reject: Chidi Okafor, ₦1,000");
    const statement = await screen.findByRole<HTMLButtonElement>("button", { name: "Mark paid: Ofada Hub, 11 Dec – 17 Dec" });
    let refuse!: (error: Error) => void;
    api.admin.decidePayout.mockImplementationOnce(() => new Promise((_, no) => { refuse = no; }));
    fireEvent.click(paid);
    type(REFERENCE, " TRF-7788 ");
    const mark = dialog("Is Chidi Okafor paid?").getByRole<HTMLButtonElement>("button", { name: "Mark paid" });
    fireEvent.click(mark);
    fireEvent.click(mark); // only the first one counts
    await waitFor(() => expect([mark, paid, reject, statement, button("Generate statements")].map((b) => b.disabled)).toEqual([true, true, true, true, true]));
    expect(mark.getAttribute("aria-busy")).toBe("true");
    api.admin.payouts.mockResolvedValueOnce([]);
    refuse(new ApiError(422, "validation_failed", "This withdrawal is already paid, with the reference TRF-5566"));
    expect(await screen.findByText("This withdrawal is already paid, with the reference TRF-5566")).toBeTruthy();
    expect(screen.getByText("No pending withdrawals")).toBeTruthy();
    fireEvent.click(button("Cancel"));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByText("This withdrawal is already paid, with the reference TRF-5566")).toBeTruthy(); // still said, on the page now
    expect(api.admin.decidePayout.mock.calls).toEqual([["rp1", true, "TRF-7788"]]);

    api.admin.markSettlementPaid.mockRejectedValueOnce(new ApiError(409, "conflict", "This statement is already paid, with the reference TRF-0001. Don't send the money again"));
    api.admin.settlements.mockResolvedValueOnce([{ ...STATEMENT, status: "paid", payout_reference: "TRF-0001" }]);
    fireEvent.click(statement);
    type(REFERENCE, "TRF-0002");
    fireEvent.click(button("Mark paid"));
    expect(await screen.findByText(/^This statement is already paid, with the reference TRF-0001\./)).toBeTruthy();
    const row = within(screen.getByText("Ofada Hub").closest("tr")!);
    expect([row.getByText("Paid"), row.getByText("TRF-0001"), row.queryByRole("button", { name: /^Mark paid/ })].map(Boolean)).toEqual([true, true, false]);
    expect(screen.queryByText(/^This withdrawal is already paid/)).toBeNull(); // that was the step before
  });

  it("a statement covers whole days that are over, names the shop and the account, and a cancelled reference pays nothing", async () => {
    vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-24T23:30:00Z") }); // half past midnight on the 25th in Lagos
    try {
      show(<FinancePage />);
      const to = screen.getByLabelText<HTMLInputElement>("Up to and including");
      // Today is not over: what a shop still sells today would be in a period that has its statement already. Where the
      // period starts is not asked for: a day that somebody typed wrong was on no statement, or on two.
      expect([to.value, to.max]).toEqual(["2026-12-24", "2026-12-24"]);
      api.admin.generateSettlements.mockResolvedValueOnce([{}, {}]);
      fireEvent.click(screen.getByRole("button", { name: "Generate statements" }));
      // Up to the midnight after the last day, which is where the next period starts.
      await waitFor(() => expect(api.admin.generateSettlements).toHaveBeenCalledWith("2026-12-24T23:00:00.000Z"));
      expect(await screen.findByText("Statements made: 2")).toBeTruthy();
      await waitFor(() => expect(button("Generate statements").disabled).toBe(false));
      fireEvent.click(button("Generate statements"));
      expect(await screen.findByText(/^Nothing new: no shop has earned/)).toBeTruthy();
    } finally {
      vi.useRealTimers();
    }
    const row = within((await screen.findByText("Ofada Hub")).closest("tr")!);
    for (const shown of ["11 Dec – 17 Dec", "Zenith Bank ••6789", "OFADA HUB LTD"]) expect(row.getByText(shown)).toBeTruthy();
    fireEvent.click(row.getByRole("button", { name: /^Mark paid/ }));
    const box = dialog("Is Ofada Hub paid?");
    expect(box.getByText(/^Only when you have sent/).textContent).toBe("Only when you have sent ₦9,000 to Zenith Bank, ••6789, OFADA HUB LTD. This does not send any money.");
    expect(box.getByRole<HTMLButtonElement>("button", { name: "Mark paid" }).disabled).toBe(true); // not without a reference
    fireEvent.click(box.getByRole("button", { name: "Cancel" }));
    expect(api.admin.markSettlementPaid).not.toHaveBeenCalled();
    expect(screen.queryByRole("alert")).toBeNull(); // to change one's mind is no fault
    fireEvent.click(row.getByRole("button", { name: /^Mark paid/ }));
    type(REFERENCE, "TRF-1234");
    fireEvent.click(button("Mark paid"));
    await waitFor(() => expect(api.admin.markSettlementPaid).toHaveBeenCalledWith("st1", "TRF-1234", 900_000));
  });

  it("says what to transfer for a statement now, and shows the unpaid ones first", async () => {
    const paid = { ...STATEMENT, id: "st0", restaurant_name: "Iya Basira", status: "paid", payout_reference: "TRF-0009", payable_kobo: null };
    const nothing = { ...STATEMENT, id: "st2", restaurant_name: "Suya Lane", net_kobo: -20_000, payable_kobo: null };
    const less = { ...STATEMENT, payable_kobo: 850_000 };
    const none = { ...STATEMENT, id: "st3", restaurant_name: "Mama Put", payable_kobo: 0 };
    api.admin.settlements.mockResolvedValue([paid, nothing, less, none]);
    api.admin.ledger.mockResolvedValueOnce({
      trial_balance: { debits_kobo: 0, credits_kobo: 0 },
      accounts: [{ account: "liability:restaurant:r1", balance_kobo: 850_000 }, { account: "liability:restaurant:r2", balance_kobo: -20_000 }, { account: "liability:rider:u1", balance_kobo: 100_000 }],
    });
    try {
      show(<FinancePage />);
      // The debt of one shop does not make what we owe another one any less.
      expect((await screen.findByText("Owed to shops")).parentElement!.textContent).toContain("₦8,500");
      expect(screen.getByText("Riders ₦1,000 · shops have had ₦200 more than they earned")).toBeTruthy();
      const row = (name: string) => within(screen.getByText(name).closest("tr")!);
      await screen.findByText("Ofada Hub");
      const names = screen.getAllByText(/^(Iya Basira|Suya Lane|Ofada Hub|Mama Put)$/).map((name) => name.textContent);
      expect(names).toEqual(["Ofada Hub", "Mama Put", "Iya Basira", "Suya Lane"]);
      expect(row("Ofada Hub").getByText("Pay ₦8,500 now: the shop has had to give something back since.")).toBeTruthy();
      expect(row("Mama Put").getByText("Nothing to pay now: the shop has had to give something back since.")).toBeTruthy();
      expect(row("Mama Put").getByRole<HTMLButtonElement>("button", { name: /^Mark paid/ }).disabled).toBe(true);
      expect([row("Suya Lane").getByText("Nothing to pay out"), row("Suya Lane").queryByRole("button")].map(Boolean)).toEqual([true, false]);
      fireEvent.click(row("Ofada Hub").getByRole("button", { name: /^Mark paid/ }));
      expect(dialog("Is Ofada Hub paid?").getByText("₦8,500")).toBeTruthy();
      type(REFERENCE, "TRF-1234");
      fireEvent.click(button("Mark paid"));
      await waitFor(() => expect(api.admin.markSettlementPaid).toHaveBeenCalledWith("st1", "TRF-1234", 850_000));
    } finally {
      api.admin.settlements.mockResolvedValue([STATEMENT]);
    }
  });

  it("calls the accounts of the books by a name, with the one for the accountant below", async () => {
    const accounts = ["cash:paystack", "liability:restaurant:r1", "suspense:new"].map((account) => ({ account, balance_kobo: 850_000 }));
    api.admin.ledger.mockResolvedValueOnce({ trial_balance: { debits_kobo: 0, credits_kobo: 0 }, accounts });
    show(<FinancePage />);
    const line = async (name: string) => (await screen.findByText(name)).closest("p")!.textContent;
    expect([await line("Our money at Paystack"), await line("Owed to the shop r1"), await line("suspense:new")])
      .toEqual(["Our money at Paystackcash:paystack₦8,500", "Owed to the shop r1liability:restaurant:r1₦8,500", "suspense:new₦8,500"]); // one that is new keeps its own
  });

  it("a transfer that the bank sent back is owed again, to a shop and to a rider", async () => {
    api.admin.settlements.mockResolvedValueOnce([{ ...STATEMENT, status: "paid", payout_reference: "TRF-0001", payable_kobo: null }]);
    show(<FinancePage />);
    fireEvent.click(await screen.findByRole("button", { name: "It came back: Ofada Hub, 11 Dec – 17 Dec" }));
    let dialog = within(screen.getByRole("dialog"));
    expect(dialog.getByText(/^Only when the transfer of ₦9,000 with the reference TRF-0001 is on our own account again/)).toBeTruthy();
    fireEvent.change(dialog.getByLabelText("What the bank says (required)"), { target: { value: "Account closed" } });
    fireEvent.click(dialog.getByRole("button", { name: "It came back" }));
    await waitFor(() => expect(api.admin.settlementCameBack).toHaveBeenCalledWith("st1", "Account closed", "TRF-0001"));
    expect(await screen.findByRole("button", { name: /^Mark paid: Ofada Hub/ })).toBeTruthy(); // read again: it waits to be paid

    expect((await screen.findByText("Chidi Okafor")) && screen.queryByRole("button", { name: /^It came back/ })).toBeNull();
    const [waiting] = await api.admin.payouts();
    api.admin.payouts.mockResolvedValueOnce([{ ...waiting, status: "paid", reference: "TRF-7788" }]).mockResolvedValueOnce([]);
    fireEvent.change(screen.getByLabelText("Withdrawals to show"), { target: { value: "paid" } });
    fireEvent.click(await screen.findByRole("button", { name: "It came back: Chidi Okafor, ₦1,000" }));
    expect(api.admin.payouts).toHaveBeenLastCalledWith("paid");
    expect(screen.queryByRole("button", { name: /^(Paid|Reject):/ })).toBeNull();
    dialog = within(screen.getByRole("dialog"));
    fireEvent.change(dialog.getByLabelText("What the bank says (required)"), { target: { value: "Wrong number" } });
    fireEvent.click(dialog.getByRole("button", { name: "It came back" }));
    await waitFor(() => expect(api.admin.payoutCameBack).toHaveBeenCalledWith("rp1", "Wrong number"));
    expect(await screen.findByText("None yet")).toBeTruthy();
  });

  it("asks about one transfer: the question is over when a colleague has sent another one", async () => {
    const paid = (payout_reference: string) => [{ ...STATEMENT, status: "paid", payout_reference, payable_kobo: null }];
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      api.admin.settlements.mockResolvedValueOnce(paid("TRF-0001"));
      show(<FinancePage />);
      fireEvent.click(await screen.findByRole("button", { name: /^It came back: Ofada Hub/ }));
      expect(within(screen.getByRole("dialog")).getByText(/with the reference TRF-0001/)).toBeTruthy();
      api.admin.settlements.mockResolvedValueOnce(paid("TRF-0002"));
      await act(async () => { await vi.advanceTimersByTimeAsync(61_000); });
      expect(await screen.findByText("TRF-0002")).toBeTruthy();
      expect(screen.queryByRole("dialog")).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("says so when someone else changed the settings first", async () => {
    api.admin.updatePricing.mockRejectedValueOnce(new ApiError(409, "conflict", "Pricing changed since version 7"));
    show(<ConfigPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Publish pricing v8" }));
    expect(await screen.findByText("Someone else changed the settings. Reload and try again.")).toBeTruthy();
    expect(api.admin.updatePricing).toHaveBeenCalledWith(expect.objectContaining({ version: 7 })); // the version it loaded
  });

  it("lets the team set every price, and shows what a trip costs with them", async () => {
    show(<ConfigPage />);
    // 5 km apart is about 6.75 km by road: ₦500 + ₦150 × 6.75, to the nearest ₦50; the rider gets ₦400 + ₦100 × 6.75.
    expect(await screen.findByText(/the customer pays about ₦1,500 for delivery and the rider gets about ₦1,075/)).toBeTruthy();
    const publish = await screen.findByRole("button", { name: "Publish pricing v8" });
    const changed: [string, string][] = [
      ["Lowest delivery fee (₦)", "700"], ["Highest delivery fee (₦)", "3000"], ["Small-order fee (₦)", "250"], ["Rider pay: start (₦)", "450"],
      ["Rider pay: lowest (₦)", "600"], ["Medium package: start (₦)", "1800"], ["Extra for the rider, large (₦)", "700"],
    ];
    for (const [label, value] of changed) fireEvent.change(screen.getByLabelText(label), { target: { value } });
    fireEvent.click(publish);
    await waitFor(() => expect(api.admin.updatePricing).toHaveBeenCalledWith({
      ...PRICING, small_order_fee_kobo: 25_000,
      delivery: { ...PRICING.delivery, min_kobo: 70_000, max_kobo: 300_000 },
      rider_pay: { base_kobo: 45_000, per_km_kobo: 10_000, min_kobo: 60_000 },
      parcel: {
        ...PRICING.parcel, base_by_size_kobo: { small: 100_000, medium: 180_000, large: 250_000 },
        rider_bonus_by_size_kobo: { small: 0, medium: 20_000, large: 70_000 },
      },
    }));
  });

  it("sets how long before the end Plus members are reminded to pay again", async () => {
    show(<GrowthPage />);
    expect((await screen.findByText("Plus members")).nextElementSibling!.textContent).toBe("12");
    const publish = await screen.findByRole("button", { name: "Publish pricing v8" });
    fireEvent.change(screen.getByLabelText("Reminder before the end (hours)"), { target: { value: "48" } });
    fireEvent.click(publish);
    fireEvent.click(publish);
    await waitFor(() => expect(api.admin.updatePricing.mock.calls).toEqual([[{ ...PRICING, plus: { ...PRICING.plus, reminder_hours: 48 } }]])); // once
    expect(document.body.textContent).not.toMatch(/wallet/i);
  });

  it("saves the points, the referrals and the group orders once, in the version that was loaded", async () => {
    api.admin.saveGrowthConfig.mockRejectedValueOnce(new ApiError(409, "conflict", "The growth settings changed since version 3"));
    show(<GrowthPage />);
    const save = await screen.findByRole("button", { name: "Save growth settings v4" });
    fireEvent.change(screen.getByLabelText("Value of 1 point (₦)"), { target: { value: "2" } });
    fireEvent.click(save);
    expect(await screen.findByText("Someone else changed the settings. Reload and try again.")).toBeTruthy();
    fireEvent.click(save);
    fireEvent.click(save);
    await waitFor(() => expect(screen.queryByText("Someone else changed the settings. Reload and try again.")).toBeNull());
    expect(api.admin.saveGrowthConfig.mock.calls).toEqual([[{ ...GROWTH, point_value_kobo: 200 }], [{ ...GROWTH, point_value_kobo: 200 }]]);
  });

  it("can ask again for the growth figures and settings that could not be read", async () => {
    api.admin.growth.mockRejectedValueOnce(down("The figures are not there right now"));
    api.admin.pricing.mockRejectedValueOnce(down("The prices are not there right now"));
    api.admin.growthConfig.mockRejectedValueOnce(down("The settings are not there right now"));
    show(<GrowthPage />);
    expect(await screen.findByText("The figures are not there right now")).toBeTruthy();
    expect(await screen.findByText("The prices are not there right now")).toBeTruthy();
    await waitFor(() => expect(api.admin.growthConfig).toHaveBeenCalledTimes(1));
    await settle();
    for (const again of screen.getAllByRole("button", { name: "Try again" })) fireEvent.click(again);
    expect(await screen.findByText("Plus members")).toBeTruthy();
    expect(await screen.findByLabelText("Reminder before the end (hours)")).toBeTruthy();
    expect(await screen.findByLabelText("Points per ₦100 spent")).toBeTruthy(); // the same button is for both of the settings
    expect(screen.queryByText(/not there right now/)).toBeNull();
  });

  it("can ask again for what is open or closed when that could not be read", async () => {
    api.admin.flags.mockRejectedValueOnce(down("Not now"));
    show(<ConfigPage />);
    expect(await screen.findByText("Not now")).toBeTruthy();
    fireEvent.click(button("Try again"));
    expect(await screen.findByRole("switch", { name: "Pharmacies" })).toBeTruthy();
    expect(screen.queryByText("Not now")).toBeNull();
  });

  it("shows the growth settings to a role that may only read them, with nothing to press", async () => {
    permissions = ["analytics:read", "config:read"];
    show(<GrowthPage />);
    const reminder = await screen.findByLabelText("Reminder before the end (hours)");
    const points = await screen.findByLabelText("Points per ₦100 spent");
    await waitFor(() => expect(api.me.get).toHaveBeenCalled());
    await settle();
    expect([reminder, points, ...screen.getAllByRole("switch")].map(locked)).toEqual([true, true, true, true, true, true]);
    expect(screen.queryAllByRole("button")).toEqual([]);
    expect(screen.getAllByText(/Only an administrator can change it\./)).toHaveLength(2);
  });

  it("opens and closes a part of Yummy Chops by its plain name", async () => {
    show(<ConfigPage />);
    expect(await screen.findByText("Pharmacies")).toBeTruthy();
    expect(screen.queryByText("pharmacies")).toBeNull(); // the settings' own name for it means nothing to the team
    const pharmacies = screen.getByRole("switch", { name: "Pharmacies" });
    await waitFor(() => expect(locked(pharmacies)).toBe(false));
    fireEvent.click(pharmacies);
    await waitFor(() => expect(api.admin.setFlag).toHaveBeenCalledWith("pharmacies", true));
  });

  it("shows the prices and what is open to a role that may only read them, with nothing to press", async () => {
    permissions = ["config:read"];
    show(<ConfigPage />);
    const commission = await screen.findByLabelText("Commission from shops (%)");
    const pharmacies = await screen.findByRole("switch", { name: "Pharmacies" });
    await waitFor(() => expect(api.me.get).toHaveBeenCalled());
    await settle();
    expect([commission, screen.getByLabelText("Highest package price (₦)"), pharmacies].map(locked)).toEqual([true, true, true]);
    expect(screen.queryByRole("button", { name: /Publish/ })).toBeNull();
    expect(screen.getByText("Pricing version 7. Only an administrator can change it.")).toBeTruthy();
    expect(screen.getByText("These work at once, for everybody. Only an administrator can change them.")).toBeTruthy();
    fireEvent.click(pharmacies);
    expect(api.admin.setFlag).not.toHaveBeenCalled();
  });
});
