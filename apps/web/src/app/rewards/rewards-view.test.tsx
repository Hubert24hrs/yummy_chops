import type { RewardsOverview } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

const overview: RewardsOverview = {
  points: 0, lifetime_points: 0, points_value_kobo: 0,
  redeem: { enabled: true, step_points: 500, step_value_kobo: 50_000, redeemable_points: 0, points_to_next: 500, min_subtotal_kobo: 200_000, valid_days: 90 },
  earn: { points_per_100_naira: 1, plus_multiplier: 1, member: false },
  referral: {
    enabled: true, code: "ADAO7K2P", friend_gets_kobo: 100_000, you_get_kobo: 100_000, min_subtotal_kobo: 300_000, terms: "",
    friends_rewarded: 0, applied: false, can_apply: true, share_text: "Order with my code ADAO7K2P",
  },
  vouchers: [], history: [],
};
const api = { rewards: { get: vi.fn(async () => overview) } };
vi.mock("@/lib/api", () => ({ useApi: () => api }));

const { RewardsView } = await import("./rewards-view");

const show = () => render(<QueryClientProvider client={new QueryClient()}><RewardsView /></QueryClientProvider>);

afterEach(cleanup);

it("a friend's code promises what it brings, and nothing while it brings nothing", async () => {
  show();
  expect(await screen.findByLabelText("Referral code")).toBeTruthy();
  expect(screen.getByText("Get ₦1,000 off your first order")).toBeTruthy();
  cleanup();
  api.rewards.get.mockResolvedValue({ ...overview, referral: { ...overview.referral, friend_gets_kobo: 0 } });
  show();
  expect(await screen.findByLabelText("Referral code")).toBeTruthy(); // it can still be entered: the server says whether it counts
  expect(document.body.textContent).not.toMatch(/off your first order/);
});
