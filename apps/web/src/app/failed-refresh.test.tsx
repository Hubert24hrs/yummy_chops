import { ApiError, type PlusOverview, type RewardsOverview, type WaybillTracking } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

// Pages that are read again while somebody looks at them, or when they come back: on a phone with a bad connection that
// fails often, and what was there must stay.
const answer = vi.fn();
vi.mock("@/lib/api", () => ({
  useApi: () => ({ groups: { mine: answer }, receipts: { list: answer }, plus: { get: answer }, rewards: { get: answer } }),
  publicApi: { waybills: { track: answer } },
}));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: { uid: "u1", displayName: "Ada" }, isGuest: false }) }));
vi.mock("@/components/require-auth", () => ({ RequireAuth: ({ children }: { children: ReactNode }) => children }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), useSearchParams: () => new URLSearchParams(), usePathname: () => "/" }));

const { GroupHub } = await import("./group/group-hub");
const { PlusView } = await import("./plus/plus-view");
const { default: ReceiptsPage } = await import("./receipts/page");
const { RewardsView } = await import("./rewards/rewards-view");
const { TrackView } = await import("./track/[code]/track-view");

const plus: PlusOverview = {
  plan: {
    enabled: true, price_kobo: 150_000, vat_kobo: 10_465, period_days: 30, free_delivery_min_subtotal_kobo: 300_000,
    service_fee_discount_bps: 5_000, points_multiplier: 2, verticals: ["food"], benefits: [],
  },
  member: false, membership: null,
};
const rewards: RewardsOverview = {
  points: 120, lifetime_points: 120, points_value_kobo: 12_000,
  redeem: { enabled: true, step_points: 500, step_value_kobo: 50_000, redeemable_points: 0, points_to_next: 380, min_subtotal_kobo: 200_000, valid_days: 90 },
  earn: { points_per_100_naira: 1, plus_multiplier: 2, member: false },
  referral: {
    enabled: true, code: "ADAO7K2P", friend_gets_kobo: 100_000, you_get_kobo: 100_000, min_subtotal_kobo: 300_000,
    friends_rewarded: 0, applied: false, can_apply: false, share_text: "",
  },
  vouchers: [], history: [],
};
const waybill: WaybillTracking = {
  tracking_code: "YC-LAG-ENU-7K2P9", origin: "Lagos", destination: "Enugu", stage: "departed", label: "Between Lagos and Enugu", step: 2,
  steps: ["Booked", "At the hub", "Between cities", "Delivered"], eta_from: "2026-12-28", eta_to: "2026-12-29", eta_text: "Mon 28 to Tue 29 Dec",
  last_mile: "door", collection_point: null, milestones: [], delivered: false,
};
const PAGES: [name: string, page: ReactNode, data: unknown, words: string][] = [
  ["group orders", <GroupHub key="1" />, [{ id: "g1", status: "open", order: null, restaurant: { id: "r1", name: "Jollof Junction" }, members: [{}, {}], is_host: true, my_share: null }], "Jollof Junction"],
  ["my receipts", <ReceiptsPage key="2" />, [{ id: "rc1", order_id: "o1", seller: "Mama Ngozi", service_name: "Food", number: "YC-1", paid_at: "2026-12-20T12:00:00Z", issued_at: "2026-12-20T12:00:00Z", total_kobo: 450_000, refunded_kobo: 0 }], "Mama Ngozi"],
  ["Plus", <PlusView key="3" />, plus, "Join for ₦1,500"],
  ["rewards", <RewardsView key="4" />, rewards, "ADAO7K2P"],
  ["a package on its way", <TrackView key="5" code="YC-LAG-ENU-7K2P9" />, waybill, "Between Lagos and Enugu"],
];
const offline = new ApiError(0, "network_error", "We couldn't reach Yummy Chops. Check your connection and try again.");

function show(page: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, retryDelay: 1 } } });
  render(<QueryClientProvider client={qc}>{page}</QueryClientProvider>);
  return qc;
}
afterEach(() => { cleanup(); answer.mockReset(); });

describe("a page that could not be read again", () => {
  it.each(PAGES)("%s: keeps what it has", async (_, page, data, words) => {
    answer.mockResolvedValueOnce(data).mockRejectedValue(offline);
    const qc = show(page);
    expect(await screen.findByText(words)).toBeTruthy();
    await act(() => qc.refetchQueries());
    expect(answer.mock.calls.length).toBeGreaterThan(1);
    expect(screen.getByText(words)).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it.each(PAGES)("%s: without anything to show it says so, and can be tried again", async (_, page, data, words) => {
    answer.mockRejectedValue(offline);
    show(page);
    expect(await screen.findByRole("alert")).toBeTruthy();
    answer.mockResolvedValue(data);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(words)).toBeTruthy();
  });
});

it("a tracking number nobody knows cannot be tried again, only corrected", async () => {
  answer.mockRejectedValue(new ApiError(404, "not_found", "Not found"));
  show(<TrackView code="YC-LAG-ENU-7K2P9" />);
  expect((await screen.findByRole("alert")).textContent).toContain("We couldn't find tracking number YC-LAG-ENU-7K2P9. Check it with the sender.");
  expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
  expect(answer).toHaveBeenCalledTimes(1);
});
