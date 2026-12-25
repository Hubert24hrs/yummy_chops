import { ApiError } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense, type ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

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
const order = (completed: boolean) => ({
  order: {
    id: "o1", short_code: "A1B2", status: completed ? "completed" : "preparing", channel: "web", restaurant_name: "Ofada Hub",
    customer_name: "Ada", customer_id: "c1", lines: [], breakdown: { total_kobo: 810_000 }, refund_total_kobo: 0, rider_name: null,
    delivery_address: null, settlement: null, completed_at: completed ? "2026-11-24T11:00:00Z" : null,
  },
  events: [],
  moves: [
    { to: "refund_pending", label: completed ? "Refund the customer" : "Cancel and refund the customer", needs_refund_amount: completed, needs_confirmation: false },
  ],
});
const api = {
  me: { get: vi.fn(async () => ({ permissions: [] })) },
  admin: {
    refunds: vi.fn(async (_status?: string): Promise<object[]> => [{ id: "rf1", order_id: "order-123456", amount_kobo: 250_000, reason: "Missing item", liability: "restaurant", status: "requested", created_at: "2026-11-24T10:00:00Z" }]),
    decideRefund: vi.fn(async (_id: string, _approve: boolean, _note?: string) => ({})),
    retryRefund: vi.fn(async (_id: string) => ({})),
    refundOutcome: vi.fn(async (_id: string, _made: boolean, _note: string) => ({})),
    payments: vi.fn(async () => [
      { id: "p1", order_id: null, purpose: "plus", reference: "YC-PLUS-1", provider: "paystack", amount_kobo: 150_000, refunded_kobo: 0, status: "succeeded", created_at: "2026-11-24T10:00:00Z" },
      { id: "p2", order_id: null, purpose: "basket", reference: "YC-B-1", provider: "paystack", amount_kobo: 900_000, refunded_kobo: 0, status: "succeeded", created_at: "2026-11-24T10:00:00Z" },
    ]),
    overview: vi.fn(async () => ({
      as_of: "2026-11-24T10:00:00Z", orders_today: 0, orders_by_status: {}, gmv_today_kobo: 0, platform_revenue_today_kobo: 0, active_orders: 0,
      stuck_orders: [], riders_online: 0, riders_busy: 0, pending_applications: 0, open_tickets: 0, pending_refunds: 0, failed_refunds: 2, flagged_payments: 0,
    })),
    analytics: vi.fn(async () => ({ series: [], forecast_next_7_days_orders: 0 })),
    carrierBalances: vi.fn(async () => ({
      carriers: [{ carrier_id: "car1", name: "ABC Transport", owed_kobo: 500_000 }, { carrier_id: "car2", name: "Peace Mass", owed_kobo: 250_000 }],
      total_owed_kobo: 750_000,
    })),
    carrierPayout: vi.fn(async (_id: string, _amount: number, _ref: string, _key: string) => ({})),
    ledger: vi.fn(async () => ({ trial_balance: { debits_kobo: 0, credits_kobo: 0 }, accounts: [] })),
    settlements: vi.fn(async () => [
      {
        id: "st1", restaurant_id: "r1", restaurant_name: "Ofada Hub", period_start: "2026-12-10T23:00:00Z", period_end: "2026-12-17T23:00:00Z",
        orders_count: 3, net_kobo: 900_000, status: "pending", payout_reference: null,
        bank: { bank_name: "Zenith Bank", account_name: "OFADA HUB LTD", account_last4: "6789" },
      },
    ]),
    generateSettlements: vi.fn(async (_from: string, _to: string) => []),
    markSettlementPaid: vi.fn(async (_id: string, _ref: string) => ({})),
    payouts: vi.fn(async () => [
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
    growthConfig: vi.fn(async () => null),
    order: vi.fn(async () => order(false)),
    riders: vi.fn(async () => []),
    transition: vi.fn(async (_id: string, _body: object) => ({})),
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

const { default: RefundsPage } = await import("./refunds/page");
const { default: CarriersPage } = await import("./carriers/page");
const { default: FinancePage } = await import("./finance/page");
const { default: ConfigPage } = await import("./config/page");
const { default: GrowthPage } = await import("./growth/page");
const { default: OrderDetail } = await import("./orders/[id]/page");
const { default: PaymentsPage } = await import("./payments/page");
const { default: OverviewPage } = await import("./page");

const known = <T,>(value: T) => Object.assign(Promise.resolve(value), { status: "fulfilled", value });
function show(page: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={qc}><Suspense fallback={<p>Loading</p>}>{page}</Suspense></QueryClientProvider>);
}
/** What the staff member answers to the browser's questions, in order (null is Cancel). */
function answers(...replies: (string | null)[]) {
  window.prompt = vi.fn(() => replies.shift() ?? null);
}
const settle = () => new Promise((done) => setTimeout(done, 30));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  query.value = "";
});

describe("money actions in the Command Centre", () => {
  it("a cancelled note does not approve or reject a refund", async () => {
    show(<RefundsPage />);
    answers(null, null, "  Checked with the kitchen ", "");
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    await settle();
    expect(api.admin.decideRefund).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(api.admin.decideRefund).toHaveBeenCalledWith("rf1", true, "Checked with the kitchen"));
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    await waitFor(() => expect(api.admin.decideRefund).toHaveBeenCalledWith("rf1", false, undefined)); // an empty note is still a yes
  });

  it("a refund the provider refused says why and can be tried again", async () => {
    query.value = "status=failed";
    api.admin.refunds.mockResolvedValueOnce([{ id: "rf2", order_id: "order-222222", amount_kobo: 810_000, reason: "Cancelled", liability: "platform", status: "failed",
      decision_note: "provider error: Insufficient balance", created_at: "2026-11-24T10:00:00Z" }]);
    show(<RefundsPage />);
    expect(await screen.findByText(/Insufficient balance/)).toBeTruthy();
    expect(api.admin.refunds).toHaveBeenCalledWith("failed"); // the link from the overview opens the failed ones
    window.confirm = vi.fn(() => false);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await settle();
    expect(api.admin.retryRefund).not.toHaveBeenCalled();
    window.confirm = vi.fn(() => true);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(api.admin.retryRefund).toHaveBeenCalledWith("rf2"));
  });

  it("a refund the provider never settled is settled by hand, with what was found", async () => {
    query.value = "status=processing";
    api.admin.refunds.mockResolvedValue([{ id: "rf3", order_id: "order-333333", amount_kobo: 810_000, reason: "Cancelled", liability: "platform", status: "processing",
      decision_note: "no answer from the payment provider", created_at: "2026-11-24T10:00:00Z", decided_at: "2026-11-24T10:00:00Z" }]);
    show(<RefundsPage />);
    answers(null, "   ", "Not in the Paystack dashboard", "Paystack shows it as processed");
    const notMade = await screen.findByRole("button", { name: "Was not made" });
    fireEvent.click(notMade); // cancelled
    fireEvent.click(notMade); // no finding given
    await settle();
    expect(api.admin.refundOutcome).not.toHaveBeenCalled();
    fireEvent.click(notMade);
    await waitFor(() => expect(api.admin.refundOutcome).toHaveBeenCalledWith("rf3", false, "Not in the Paystack dashboard"));
    fireEvent.click(screen.getByRole("button", { name: "Was made" }));
    await waitFor(() => expect(api.admin.refundOutcome).toHaveBeenCalledWith("rf3", true, "Paystack shows it as processed"));
  });

  it("a refund Paystack stopped at says what it waits for, and is settled by hand without waiting an hour", async () => {
    query.value = "status=needs_attention";
    api.admin.refunds.mockResolvedValue([{ id: "rf4", order_id: "order-444444", amount_kobo: 810_000, reason: "Cancelled", liability: "platform", status: "needs_attention",
      decision_note: "the payment provider needs the customer's bank details to send this refund", created_at: new Date().toISOString(), decided_at: new Date().toISOString() }]);
    show(<RefundsPage />);
    expect(await screen.findByText("Paystack needs the customer's bank details to send this refund")).toBeTruthy();
    expect(api.admin.refunds).toHaveBeenCalledWith("needs_attention");
    const row = within(screen.getByText("Cancelled").closest("tr")!);
    expect(row.getByText("needs attention")).toBeTruthy();
    expect(screen.queryByText(/the payment provider needs/)).toBeNull(); // said once
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull(); // the provider still has this one
    answers("The customer has the money");
    fireEvent.click(row.getByRole("button", { name: "Was made" }));
    await waitFor(() => expect(api.admin.refundOutcome).toHaveBeenCalledWith("rf4", true, "The customer has the money"));
  });

  it("the overview points at refunds that failed or need attention", async () => {
    show(<OverviewPage />);
    const line = within(await screen.findByText(/2 refunds did not go through: the customers are still waiting for them/));
    expect(line.getByRole("link", { name: "failed" }).getAttribute("href")).toBe("/refunds?status=failed");
    expect(line.getByRole("link", { name: "needs attention" }).getAttribute("href")).toBe("/refunds?status=needs_attention");
    expect(screen.queryByText("No payment and no refund went wrong.")).toBeNull();
  });

  it("payments that belong to no single order say what they were for", async () => {
    show(<PaymentsPage />);
    expect(await screen.findByText("Yummy Chops Plus")).toBeTruthy();
    expect(screen.getByText("Several orders")).toBeTruthy();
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

  it("a carrier payout sent again after a network error is the same request, so it is recorded once", async () => {
    show(<CarriersPage />);
    const record = within((await screen.findByText("ABC Transport")).closest("tr")!).getByRole("button", { name: "Record payout" });
    answers("5000", null); // cancelled at the bank reference
    fireEvent.click(record);
    await settle();
    expect(api.admin.carrierPayout).not.toHaveBeenCalled();

    api.admin.carrierPayout.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops. Check your connection and try again."));
    answers("5000", "TRF-0001", "5000", "TRF-0001", "5000", "TRF-0002");
    fireEvent.click(record);
    expect(await screen.findByText(/We couldn't reach Yummy Chops/)).toBeTruthy();
    fireEvent.click(record);
    await waitFor(() => expect(api.admin.carrierPayout).toHaveBeenCalledTimes(2));
    fireEvent.click(record);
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
    window.confirm = vi.fn(() => false);
    answers(null);
    fireEvent.click(row.getByRole("button", { name: "Reject" }));
    fireEvent.click(row.getByRole("button", { name: "Paid" }));
    await settle();
    expect(window.confirm).toHaveBeenCalledWith("Reject this withdrawal request?");
    expect(api.admin.decidePayout).not.toHaveBeenCalled();

    window.confirm = vi.fn(() => true);
    fireEvent.click(row.getByRole("button", { name: "Reject" }));
    await waitFor(() => expect(api.admin.decidePayout).toHaveBeenCalledWith("rp1", false, undefined));
  });

  it("a statement covers whole days that are over, names the shop and the account, and a cancelled reference pays nothing", async () => {
    vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-24T23:30:00Z") }); // half past midnight on the 25th in Lagos
    try {
      show(<FinancePage />);
      const to = screen.getByLabelText<HTMLInputElement>("To");
      // Today is not over: what a shop still sells today would be in a period that has its statement already.
      expect([screen.getByLabelText<HTMLInputElement>("From").value, to.value, to.max]).toEqual(["2026-12-18", "2026-12-24", "2026-12-24"]);
      fireEvent.click(screen.getByRole("button", { name: "Generate statements" }));
      // Up to the midnight after the last day, which is where the next period starts.
      await waitFor(() => expect(api.admin.generateSettlements).toHaveBeenCalledWith("2026-12-17T23:00:00.000Z", "2026-12-24T23:00:00.000Z"));
    } finally {
      vi.useRealTimers();
    }
    const row = within((await screen.findByText("Ofada Hub")).closest("tr")!);
    for (const shown of ["11 Dec – 17 Dec", "Zenith Bank ••6789", "OFADA HUB LTD"]) expect(row.getByText(shown)).toBeTruthy();
    answers(null);
    fireEvent.click(row.getByRole("button", { name: "Mark paid" }));
    await settle();
    expect(api.admin.markSettlementPaid).not.toHaveBeenCalled();
    expect(screen.queryByText("A bank reference is required")).toBeNull();
    answers("TRF-1234");
    fireEvent.click(row.getByRole("button", { name: "Mark paid" }));
    await waitFor(() => expect(api.admin.markSettlementPaid).toHaveBeenCalledWith("st1", "TRF-1234"));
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
    const changed: [string, string][] = [
      ["Lowest delivery fee (₦)", "700"], ["Highest delivery fee (₦)", "3000"], ["Small-order fee (₦)", "250"], ["Rider pay: start (₦)", "450"],
      ["Rider pay: lowest (₦)", "600"], ["Medium package: start (₦)", "1800"], ["Extra for the rider, large (₦)", "700"],
    ];
    for (const [label, value] of changed) fireEvent.change(screen.getByLabelText(label), { target: { value } });
    fireEvent.click(screen.getByRole("button", { name: "Publish pricing v8" }));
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
    fireEvent.change(await screen.findByLabelText("Reminder before the end (hours)"), { target: { value: "48" } });
    fireEvent.click(screen.getByRole("button", { name: "Publish pricing v8" }));
    await waitFor(() => expect(api.admin.updatePricing).toHaveBeenCalledWith({ ...PRICING, plus: { ...PRICING.plus, reminder_hours: 48 } }));
    expect(document.body.textContent).not.toMatch(/wallet/i);
  });

  it("opens and closes a part of Yummy Chops by its plain name", async () => {
    show(<ConfigPage />);
    expect(await screen.findByText("Pharmacies")).toBeTruthy();
    expect(screen.queryByText("pharmacies")).toBeNull(); // the settings' own name for it means nothing to the team
    fireEvent.click(screen.getByRole("switch", { name: "Pharmacies" }));
    await waitFor(() => expect(api.admin.setFlag).toHaveBeenCalledWith("pharmacies", true));
  });

  it("offers a part refund only for a completed order", async () => {
    show(<OrderDetail params={known({ id: "o1" })} />);
    fireEvent.change(await screen.findByLabelText("Step"), { target: { value: "refund_pending" } });
    expect(screen.getByText(/This order is not completed yet, so the customer is refunded in full \(₦8,100\)/)).toBeTruthy();
    expect(screen.queryByLabelText("Refund amount (₦, optional)")).toBeNull();
    cleanup();

    api.admin.order.mockResolvedValue(order(true));
    show(<OrderDetail params={known({ id: "o1" })} />);
    fireEvent.change(await screen.findByLabelText("Step"), { target: { value: "refund_pending" } });
    fireEvent.change(screen.getByLabelText("Refund amount (₦, optional)"), { target: { value: "1500" } });
    fireEvent.change(screen.getByLabelText("Reason (required)"), { target: { value: "Missing drink" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() => expect(api.admin.transition).toHaveBeenCalledWith("o1", expect.objectContaining({ to: "refund_pending", refund_amount_kobo: 150_000 })));
  });
});
