import { ApiError } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { Suspense } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const goTo = vi.fn();
const base = {
  id: "o1", short_code: "PAY123", status: "pending_payment", vertical: "food", restaurant_name: "Ofada Hub", restaurant_id: "r1", fulfillment: "delivery",
  lines: [{ item_id: "ofada", quantity: 1, name: "Ofada rice", line_total_kobo: 350_000, selection_labels: [], notes: null }],
  breakdown: { subtotal_kobo: 350_000, delivery_fee_kobo: 80_000, service_fee_kobo: 20_000, small_order_fee_kobo: 0, vat_kobo: 0, discount_kobo: 0, total_kobo: 450_000 },
  payment: { provider: null as string | null, reference: null as string | null, status: "unpaid", paid_at: null as string | null },
  progress: { step: 0, total_steps: 5, label: "Awaiting payment" }, delivery_address: null, refund_total_kobo: 0, reviewed: false,
  scheduled_for: null, estimated_delivery_at: null, created_at: "2026-12-25T12:00:00Z", completed_at: null,
};
const paid = { provider: "paystack", reference: "ref", status: "paid", paid_at: "2026-12-25T12:01:00Z" };
let order: object = base;
const api = {
  orders: {
    get: vi.fn(async () => order), codes: vi.fn(async () => ({ delivery_code: "1234", pickup_code: "5678" })), tracking: vi.fn(), cancel: vi.fn(),
    checkout: vi.fn(async (_id: string, _key: string) => ({
      order_id: "o1", status: "pending_payment", provider: "paystack", reference: "ref-2", authorization_url: "https://checkout.test/o1",
      amount_kobo: 450_000, payment_status: "pending",
    })),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: { uid: "u1", isAnonymous: true }, isGuest: true, loading: false }) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }), usePathname: () => "/orders/o1" }));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a> }));

const { default: OrderPage } = await import("./page");

/** A promise React's `use` reads at once (as Next.js passes already-known route params), so nothing suspends. */
const known = <T,>(value: T) => Object.assign(Promise.resolve(value), { status: "fulfilled", value });
async function show(over: object) {
  order = { ...base, ...over };
  await act(async () => {
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>
        <Suspense><OrderPage params={known({ id: "o1" })} /></Suspense>
      </QueryClientProvider>,
    );
  });
}

beforeEach(() => vi.stubGlobal("location", Object.assign(new URL("http://localhost:3000/orders/o1"), { assign: goTo })));
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("the order page and paying", () => {
  it("an order that is not paid yet can still be paid on the payment page", async () => {
    await show({});
    expect(await screen.findByText("Payment hasn't been completed for this order yet.")).toBeTruthy();
    expect(api.orders.codes).not.toHaveBeenCalled(); // the delivery code comes with the payment

    api.orders.checkout.mockRejectedValueOnce(new ApiError(503, "error", "The payment page is not available for a moment"));
    fireEvent.click(screen.getByRole("button", { name: "Complete payment" }));
    expect(await screen.findByText("The payment page is not available for a moment")).toBeTruthy();
    expect(goTo).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Complete payment" }));
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/o1"));
    expect(api.orders.checkout).toHaveBeenLastCalledWith("o1", expect.stringMatching(/^checkout-/));
    expect(document.body.textContent).not.toMatch(/wallet|pay on delivery|cash/i);
  });

  it("a paid order shows its delivery code and no way to pay again", async () => {
    await show({ status: "preparing", payment: paid, progress: { step: 2, total_steps: 5, label: "Being prepared" } });
    expect(await screen.findByText("1234")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Complete payment" })).toBeNull();
    expect(document.body.textContent).not.toMatch(/wallet|pay on delivery|cash/i);
  });

  it("says what was refunded", async () => {
    await show({ status: "refunded", payment: { ...paid, status: "refunded" }, refund_total_kobo: 450_000, progress: { step: -1, total_steps: 5, label: "Refunded" } });
    expect((await screen.findAllByText(/^Refunded/)).some((e) => e.textContent === "Refunded ₦4,500")).toBe(true);
    expect(document.body.textContent).not.toMatch(/wallet/i);
  });
});
