import type { GrowthConfig, GrowthStats, PlusPlanConfig, PricingConfig } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

const PLUS: PlusPlanConfig = {
  enabled: true, price_kobo: 150_000, period_days: 30, free_delivery_min_subtotal_kobo: 300_000, service_fee_discount_bps: 5_000, verticals: ["food"], points_multiplier: 2, reminder_hours: 72,
};
const PRICING = { version: 7, default_commission_bps: 1_500, plus: PLUS } as PricingConfig;
const GROWTH: GrowthConfig = {
  version: 3, points_enabled: true, points_per_100_naira: 1, point_value_kobo: 100, redeem_step_points: 500, redeem_min_subtotal_kobo: 200_000, redeem_valid_days: 90,
  referrals_enabled: true, referee_reward_kobo: 100_000, referee_min_subtotal_kobo: 300_000, referrer_reward_kobo: 100_000, referrer_monthly_cap: 10, referral_valid_days: 30,
  group_orders_enabled: true, group_max_members: 10, group_open_hours: 3,
};
const STATS = {
  plus: { active_members: 12, ending_in_7_days: 3, revenue_kobo: 1_800_000 },
  rewards: { points_outstanding: 40, points_outstanding_value_kobo: 4_000, customers_with_points: 2, referred_customers: 1, referrals_rewarded: 1, vouchers: {} },
} as unknown as GrowthStats;
const api = {
  me: { get: vi.fn(async () => ({ permissions: ["analytics:read", "config:write"] })) },
  admin: {
    growth: vi.fn(async () => STATS), pricing: vi.fn(async () => PRICING), growthConfig: vi.fn(async () => GROWTH),
    updatePricing: vi.fn(async (config: PricingConfig) => config), saveGrowthConfig: vi.fn(async (config: GrowthConfig) => config),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));

const { default: GrowthPage } = await import("./page");
const field = (label: string) => screen.getByLabelText<HTMLInputElement>(label);
const enter = (label: string, value: string) => fireEvent.change(field(label), { target: { value } });

afterEach(() => { cleanup(); vi.clearAllMocks(); });

it("saves neither the plan nor the rewards with a field that somebody emptied, and a 0 only when it was typed", async () => {
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><GrowthPage /></QueryClientProvider>);
  const publish = await screen.findByRole<HTMLButtonElement>("button", { name: "Publish pricing v8" });
  const save = await screen.findByRole<HTMLButtonElement>("button", { name: "Save growth settings v4" });
  for (const [label, button, other] of [["Price (₦, VAT included)", publish, save], ["Reminder before the end (hours)", publish, save], ["Value of 1 point (₦)", save, publish], ["Open for (hours)", save, publish]] as const) {
    const before = field(label).value;
    enter(label, "");
    expect([field(label).value, screen.getByRole("alert").textContent, button.disabled, other.disabled]).toEqual(["", "Enter a number", true, false]);
    expect(screen.getByText("A field is empty. Enter a number there first.")).toBeTruthy();
    enter(label, before);
    expect([screen.queryByRole("alert"), button.disabled]).toEqual([null, false]);
  }
  enter("Service fee discount (%)", "12.5");
  fireEvent.click(publish);
  await waitFor(() => expect(api.admin.updatePricing.mock.calls).toEqual([[{ ...PRICING, plus: { ...PLUS, service_fee_discount_bps: 1_250 } }]]));
  enter("Points per ₦100 spent", "0");
  enter("Reward for inviting (₦)", "750.5");
  fireEvent.click(save);
  await waitFor(() => expect(api.admin.saveGrowthConfig.mock.calls).toEqual([[{ ...GROWTH, points_per_100_naira: 0, referrer_reward_kobo: 75_050 }]]));
});
