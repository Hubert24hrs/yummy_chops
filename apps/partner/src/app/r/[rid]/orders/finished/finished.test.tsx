import { ApiError, ORDER_STATUS, type Order, type OrderStatus } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

const order = (short_code: string, status: OrderStatus, over: Partial<Order> = {}) => ({
  id: `o-${short_code}`, short_code, status, customer_name: "Ada Obi", restaurant_id: "r-main", fulfillment: "delivery", lines: [], payment: { status: "paid" },
  created_at: "2026-11-24T10:00:00Z", restaurant_earning_kobo: 595_000, actions: {}, ...over,
}) as unknown as Order;

let over: Order[] = [];
const api = {
  orders: { get: vi.fn(async (id: string) => over.find((o) => o.id === id)!) },
  partner: {
    orders: vi.fn(async (_rid: string, _status: OrderStatus[]) => over),
    restaurants: vi.fn(async () => [{ role: "staff", restaurant: { id: "r-main" } }]),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));
let path = "/r/r-main/orders/finished";
vi.mock("next/navigation", () => ({ usePathname: () => path }));

const { default: FinishedOrders } = await import("./page");
const { default: OrdersBoard } = await import("../page");
const { default: OrdersLayout } = await import("../layout");

/** A promise React's `use` reads at once (as Next.js passes already-known route params), so nothing suspends. */
const known = <T,>(value: T) => Object.assign(Promise.resolve(value), { status: "fulfilled", value });
function show(opened?: string, Page = FinishedOrders) {
  const params = known({ rid: "r-main" });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Suspense fallback={<p>Loading</p>}><OrdersLayout params={params}><Page params={params} searchParams={known({ order: opened })} /></OrdersLayout></Suspense>
    </QueryClientProvider>,
  );
}
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  path = "/r/r-main/orders/finished";
});

describe("the orders that are over", () => {
  it("lists them with what the shop earned, and opens the card of one", async () => {
    over = [
      order("D0NE", "completed", { created_at: "2026-11-25T10:00:00Z" }), order("H0ME", "delivered", { customer_name: null }),
      order("BACK", "refunded", { cancellation: { by: "customer", text: "The customer cancelled this order." } }), order("L00K", "disputed"),
    ];
    show();
    const rows = within(await screen.findByRole("list", { name: "Finished orders" })).getAllByRole("link");
    expect(rows.map((row) => [...row.querySelectorAll("span:not(:has(span))")].map((part) => part.textContent))).toEqual([
      ["#D0NE", "25 Nov, 11:00 AM · Ada Obi", "Completed", "₦5,950"], ["#H0ME", "24 Nov, 11:00 AM · Customer", "Delivered", "₦5,950"],
      // The customer got the money back, or our team still looks into it: the order's own figure is not what the shop gets.
      ["#BACK", "24 Nov, 11:00 AM · Ada Obi", "Refunded"], ["#L00K", "24 Nov, 11:00 AM · Ada Obi", "Under review"],
    ]);
    expect(rows[2]!.getAttribute("href")).toBe("/r/r-main/orders/finished?order=o-BACK");
    expect(screen.queryByText(/newest/)).toBeNull();

    cleanup();
    show("o-BACK");
    const card = await screen.findByRole("region", { name: "The order you opened" });
    expect(document.activeElement).toBe(card);
    expect(await within(card).findByText("The customer cancelled this order.")).toBeTruthy();
    expect(within(card).getByRole("link", { name: "Close" }).getAttribute("href")).toBe("/r/r-main/orders/finished");
  });

  it("asks for them only when it is opened, and every order that a shop has is here or on the board, never both", async () => {
    over = [];
    path = "/r/r-main/orders";
    show(undefined, OrdersBoard);
    await screen.findByText("No active orders");
    expect(api.partner.orders).toHaveBeenCalledTimes(1);
    const ways = () => within(screen.getByRole("navigation", { name: "Orders" })).getAllByRole("link").map((a) => [a.textContent, a.getAttribute("href"), a.getAttribute("aria-current")]);
    expect(ways()).toEqual([["Now", "/r/r-main/orders", "page"], ["Finished", "/r/r-main/orders/finished", null]]);

    cleanup();
    path = "/r/r-main/orders/finished";
    show();
    expect(await screen.findByText("No finished orders yet")).toBeTruthy();
    expect(ways().map((way) => way[2])).toEqual([null, "page"]);
    // The others are not paid yet, wait for their time, or were called off without ever being paid.
    const asked = [...api.partner.orders.mock.calls.flatMap((call) => call[1]), "draft", "pending_payment", "paid", "cancelled"];
    expect(asked.sort()).toEqual(Object.keys(ORDER_STATUS).sort());
  });

  it("says when there are more than it can show, and why there are none", async () => {
    over = Array.from({ length: 100 }, (_, i) => order(`N${i}`, "completed"));
    show();
    expect(await screen.findByText("These are the newest 100.")).toBeTruthy();
    cleanup();
    api.partner.orders.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    show();
    expect(await screen.findByText("We couldn't reach Yummy Chops.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.getAllByRole("listitem")).toHaveLength(100));
  });
});
