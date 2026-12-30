import { ApiError, type RewardsOverview } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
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
const redeemed = { voucher: { code: "YCP-M4NZM5", description: "500 Yummy points", value_kobo: 50_000, min_subtotal_kobo: 200_000, ends_at: null, source: "points" } };
const api = { rewards: { get: vi.fn(async () => overview), redeem: vi.fn(async (_points: number, _key: string) => redeemed) } };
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

it("asks before points are taken, and answers beside the button", async () => {
  const rich = { ...overview, points: 600, redeem: { ...overview.redeem, redeemable_points: 500, points_to_next: 400 } };
  api.rewards.get.mockResolvedValue(rich);
  show();
  const press = async () => fireEvent.click(await screen.findByRole("button", { name: "500 points → ₦500" }));
  await press();
  const question = screen.getByRole("dialog", { name: "Turn 500 points into ₦500 off?" });
  expect(question.textContent).toContain("A voucher for one order from ₦2,000, valid 90 days. It can't be turned back into points.");
  fireEvent.click(screen.getByRole("button", { name: "Keep my points" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(api.rewards.redeem).not.toHaveBeenCalled();

  // A refusal stands in the question: the page behind it is covered.
  api.rewards.redeem.mockRejectedValueOnce(new ApiError(409, "conflict", "You don't have enough points"));
  await press();
  const yes = () => fireEvent.click(screen.getByRole("button", { name: "Yes, get the voucher" }));
  yes();
  expect((await within(screen.getByRole("dialog")).findByRole("alert")).textContent).toBe("You don't have enough points");

  api.rewards.get.mockResolvedValue({ ...rich, points: 100, redeem: { ...rich.redeem, redeemable_points: 0 } }); // none left for another one
  yes();
  const answer = await screen.findByRole("status");
  expect(answer.textContent).toBe("Your ₦500 voucher YCP-M4NZM5 is ready. Pick it at checkout.");
  expect(screen.queryByRole("dialog")).toBeNull();
  await waitFor(() => expect(screen.queryByRole("button", { name: /points →/ })).toBeNull());
  expect(screen.getByRole("status").parentElement!.textContent).toContain("Turn points into a voucher");
  expect(api.rewards.redeem.mock.calls.map(([points]) => points)).toEqual([500, 500]);
});
