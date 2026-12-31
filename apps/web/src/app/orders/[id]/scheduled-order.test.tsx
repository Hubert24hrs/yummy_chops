import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, render, screen } from "@testing-library/react";
import { Suspense } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

const scheduled = {
  id: "o1", short_code: "SCH123", status: "paid", vertical: "food", restaurant_name: "Ofada Hub", restaurant_id: "r1", fulfillment: "delivery",
  lines: [{ item_id: "ofada", quantity: 1, name: "Ofada rice", line_total_kobo: 350_000, selection_labels: [], notes: null }],
  breakdown: { subtotal_kobo: 350_000, delivery_fee_kobo: 80_000, service_fee_kobo: 20_000, small_order_fee_kobo: 0, vat_kobo: 0, discount_kobo: 0, total_kobo: 450_000 },
  payment: { provider: "paystack", reference: "ref", status: "paid", paid_at: "2027-01-05T12:00:00Z" },
  progress: { step: 1, total_steps: 5, label: "Scheduled" }, delivery_address: null, refund_total_kobo: 0, reviewed: false,
  scheduled_for: "2099-01-08T12:00:00Z", estimated_delivery_at: "2099-01-08T12:00:00Z", created_at: "2027-01-05T12:00:00Z", completed_at: null, // never today
  actions: { pay: false, cancel: true, edit_instructions: true, reorder: false, review: false, report_problem: true, not_received: false },
  cancel_note: "You get all your money back.",
};
const api = {
  orders: {
    get: vi.fn(async () => scheduled), codes: vi.fn(async () => ({ delivery_code: "1234", pickup_code: "5678" })), tracking: vi.fn(), events: vi.fn(async () => []), cancel: vi.fn(),
    refunds: vi.fn(async () => []),
  },
  support: { mine: vi.fn(async () => []) },
};
vi.mock("@/lib/api", () => ({ useApi: () => api, publicApi: { catalog: { publicConfig: async () => ({}) } } }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: { uid: "u1", isAnonymous: true }, isGuest: true, loading: false }) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }), usePathname: () => "/orders/o1" }));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a> }));

const { default: OrderPage } = await import("./page");
afterEach(cleanup);

/** A promise React's `use` reads at once (as Next.js passes already-known route params), so nothing suspends. */
const known = <T,>(value: T) => Object.assign(Promise.resolve(value), { status: "fulfilled", value });

describe("a scheduled order that waits for its time", () => {
  it("says the day it is for, when the shop gets it, and can be cancelled", async () => {
    await act(async () => {
      render(
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <Suspense><OrderPage params={known({ id: "o1" })} /></Suspense>
        </QueryClientProvider>,
      );
    });
    expect(await screen.findByText(/^Scheduled for 8 Jan,? 1:00 pm$/i)).toBeTruthy();
    expect(screen.getByText(/Ofada Hub gets it in time for that/)).toBeTruthy();
    expect(screen.getByText(/^8 Jan,? 1:00 pm$/i)).toBeTruthy(); // the estimate, with its day
    expect(screen.getByRole("button", { name: /Cancel order/ })).toBeTruthy();
    expect(screen.getByText("You get all your money back.")).toBeTruthy();
  });
});
