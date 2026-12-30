import { ApiError, type Settlement } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { Suspense } from "react";
import { afterEach, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 });

const statement = (id: string, net_kobo: number, over: Partial<Settlement> = {}): Settlement => ({
  id, restaurant_id: "r-main", period_start: "2026-12-17T23:00:00Z", period_end: "2026-12-24T23:00:00Z", orders_count: 14, gross_kobo: 8_000_000,
  commission_kobo: 1_200_000, adjustments_kobo: net_kobo - 6_800_000, net_kobo, status: "pending", payout_reference: null, ...over,
});
const api = { partner: { settlements: vi.fn(async (_rid: string): Promise<Settlement[]> => []) } };
vi.mock("@/lib/api", () => ({ useApi: () => api }));

const { default: PayoutsPage } = await import("./page");
const known = <T,>(value: T) => Object.assign(Promise.resolve(value), { status: "fulfilled", value });
function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <Suspense fallback={<p>Loading</p>}><PayoutsPage params={known({ rid: "r-main" })} /></Suspense>
    </QueryClientProvider>,
  );
  return qc;
}
/** The table's rows, the headings first. */
const rows = () => screen.getAllByRole("row").map((row) => [...row.children].map((cell) => cell.textContent));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

it("says in plain words what was sold, what was paid, and when there is nothing to pay", async () => {
  api.partner.settlements.mockResolvedValueOnce([
    statement("s4", 6_800_000), statement("s3", 850_000, { status: "paid", payout_reference: "TRF-1" }),
    statement("s2", 0), statement("s1", -200_000), // Paystack sent it all already; a refund that the shop still owes
  ]);
  show();
  expect(await screen.findByRole("heading", { name: "Payouts" })).toBeTruthy();
  expect(screen.getByText(/"Sales" also has what we pay you for orders that you prepared but that were then cancelled or not delivered\./)).toBeTruthy();
  await screen.findByRole("table");
  expect(rows()).toEqual([
    ["Period", "Payout", "Status", "Orders", "Sales", "Commission", "Other changes"], // a phone shows the first three
    ["18 Dec – 24 Dec", "₦68,000", "Not paid yet", "14", "₦80,000", "₦12,000", "₦0"],
    ["18 Dec – 24 Dec", "₦8,500", "Paid", "14", "₦80,000", "₦12,000", "-₦59,500"],
    ["18 Dec – 24 Dec", "₦0", "Nothing to pay out", "14", "₦80,000", "₦12,000", "-₦68,000"],
    ["18 Dec – 24 Dec", "-₦2,000", "Nothing to pay out", "14", "₦80,000", "₦12,000", "-₦70,000"],
  ]);
  expect(document.body.textContent).not.toMatch(/ledger|settlement|wallet|cash/i);
});

it("says why it can't be shown, can try again, and says that there is nothing yet", async () => {
  api.partner.settlements.mockRejectedValueOnce(new ApiError(403, "forbidden", "You do not have access to this shop"));
  show();
  expect(await screen.findByText("You do not have access to this shop")).toBeTruthy();
  const again = screen.getByRole("button", { name: "Try again" });
  expect(again.className).toContain("min-h-11"); // big enough for a finger, wherever something can't be shown
  fireEvent.click(again);
  expect(await screen.findByText("No payouts yet")).toBeTruthy();
});

it("keeps the payouts on the screen when they can't be read again", async () => {
  api.partner.settlements.mockResolvedValueOnce([statement("s1", 6_800_000)]);
  const qc = show();
  await screen.findByRole("table");
  api.partner.settlements.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
  await act(() => qc.invalidateQueries({ queryKey: ["settlements", "r-main"] }));
  await waitFor(() => expect(qc.getQueryState(["settlements", "r-main"])?.status).toBe("error"));
  await act(() => new Promise((r) => setTimeout(r, 30))); // the page hears of it a moment later
  expect(rows()).toHaveLength(2);
});
