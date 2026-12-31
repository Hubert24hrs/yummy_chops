import { ApiError } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider, focusManager } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const push = vi.fn();
const order = (status: string, over: object = {}) => ({
  id: "o1", short_code: "ABC123", status, vertical: "food", fulfillment: "delivery", restaurant_name: "Ofada Hub", lines: [{ quantity: 1, name: "Ofada rice" }],
  breakdown: { total_kobo: 450_000 }, created_at: "2026-11-24T12:00:00Z", progress: { step: 2, total_steps: 5, label: "Preparing your food" },
  estimated_delivery_at: null, ...over,
});
const api = { orders: { list: vi.fn(async (_limit: number) => [] as object[]), summary: vi.fn(async (): Promise<object> => ({ orders_count: 0 })), reorderLines: vi.fn() } };
const menu = {
  restaurant: { id: "r1", name: "Ofada Hub" }, option_groups: {},
  sections: [{ category: {}, items: [{ id: "ofada", name: "Ofada rice", price_kobo: 350_000, is_available: true, option_group_ids: [] }] }],
};
vi.mock("@/lib/api", () => ({ useApi: () => api, publicApi: { catalog: { restaurant: async () => menu } } }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: { uid: "u1", isAnonymous: true }, isGuest: true, loading: false }) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn() }), usePathname: () => "/orders" }));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a> }));

const { default: OrdersPage } = await import("./page");
const { CartProvider, STORAGE_KEY } = await import("@/lib/cart");

/** The site's own defaults: answers are kept for 30 s and not read again on focus (components/providers.tsx). */
function show(qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 30_000, refetchOnWindowFocus: false } } })) {
  render(<QueryClientProvider client={qc}><CartProvider><OrdersPage /></CartProvider></QueryClientProvider>);
  return qc;
}

afterEach(() => {
  cleanup();
  window.localStorage.clear();
  vi.useRealTimers();
  vi.clearAllMocks();
  api.orders.list.mockImplementation(async () => []);
  api.orders.summary.mockImplementation(async () => ({ orders_count: 0 }));
});

describe("orders page", () => {
  it("reads the list again when it opens, even with an empty answer from before paying", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 30_000, refetchOnWindowFocus: false } } });
    qc.setQueryData(["orders"], []); // read a moment ago, before the order existed
    api.orders.list.mockResolvedValue([order("paid")]);
    show(qc);
    expect(await screen.findByText("Ofada Hub")).toBeTruthy();
    expect(api.orders.list).toHaveBeenCalledTimes(1);
  });

  it("reads it again every 10 s while an order is in progress, and when the customer comes back to the tab", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    api.orders.list.mockResolvedValue([order("preparing")]);
    show();
    await waitFor(() => expect(api.orders.list).toHaveBeenCalledTimes(1));
    await act(() => vi.advanceTimersByTimeAsync(10_000));
    await waitFor(() => expect(api.orders.list).toHaveBeenCalledTimes(2));

    // Delivered and completed: nothing in progress, so no more asking on a timer.
    api.orders.list.mockResolvedValue([order("completed")]);
    await act(() => vi.advanceTimersByTimeAsync(10_000));
    await waitFor(() => expect(api.orders.list).toHaveBeenCalledTimes(3));
    await act(() => vi.advanceTimersByTimeAsync(30_000));
    expect(api.orders.list).toHaveBeenCalledTimes(3);

    act(() => { focusManager.setFocused(false); });
    act(() => { focusManager.setFocused(true); });
    await waitFor(() => expect(api.orders.list).toHaveBeenCalledTimes(4));
    focusManager.setFocused(undefined);
  });

  it("says where each order is in the server's words, and when it arrives", async () => {
    vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-25T12:30:00Z") });
    api.orders.list.mockResolvedValue([
      order("rider_assigned", {
        progress: { step: 2, total_steps: 5, label: "Preparing your food, rider on the way" }, late: true,
        estimated_delivery_at: "2026-12-25T13:20:00Z", promised_delivery_at: "2026-12-25T13:05:00Z",
      }),
      order("submitted_to_restaurant", { id: "o2", progress: { step: 1, total_steps: 5, label: "Sent to restaurant" } }),
    ]);
    show();
    expect(await screen.findByText("Preparing your food, rider on the way")).toBeTruthy();
    expect(screen.getByText("2:20 PM").parentElement!.textContent).toBe("Arrives about 2:20 PM was 2:05 PM");
    expect(screen.getByText("Sent to restaurant")).toBeTruthy();
    expect(screen.queryByText("New order")).toBeNull(); // that is what the shop reads
  });

  it("says for when an order is that is not paid yet", async () => {
    api.orders.list.mockResolvedValue([
      order("pending_payment", { progress: { step: 0, total_steps: 5, label: "Awaiting payment" }, scheduled_for: "2026-12-31T12:00:00Z", estimated_delivery_at: "2026-12-31T12:00:00Z" }),
    ]);
    show();
    expect(await screen.findByText(/^For Thu 31 Dec,? 1:00 PM$/)).toBeTruthy();
    expect(screen.queryByText(/^Arrives/)).toBeNull();
  });

  it("counts in words", async () => {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify({
      vertical: "food",
      items: [{ key: "k1", restaurant_id: "r1", restaurant_name: "Ofada Hub", vertical: "food", item_id: "ofada", name: "Ofada rice", quantity: 1, unit_price_kobo: 350_000, selections: [], selection_labels: [] }],
    }));
    const summary = { total_spent_kobo: 450_000, this_month_spent_kobo: 0, by_vertical: {}, refunded_kobo: 0 };
    api.orders.summary.mockResolvedValue({ ...summary, orders_count: 40 });
    show();
    expect(await screen.findByText("1 item · ₦3,500")).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: "History" }));
    expect(await screen.findByText("40 paid orders · ₦0 this month")).toBeTruthy();
    cleanup();
    api.orders.summary.mockResolvedValue({ ...summary, orders_count: 1 });
    show();
    fireEvent.click(screen.getByRole("tab", { name: "History" }));
    expect(await screen.findByText("1 paid order · ₦0 this month")).toBeTruthy();
  });

  it("keeps an order that still has to be paid under In progress, and finished ones under History", async () => {
    api.orders.list.mockResolvedValue([
      order("draft", { restaurant_name: "Unpaid Kitchen", actions: { pay: true } }),
      order("refunded", {
        id: "o2", restaurant_name: "Closed Kitchen", progress: { step: -1, total_steps: 5, label: "Refunded" },
        cancellation: { by: "shop", text: "Closed Kitchen could not take your order: the kitchen is closed." },
      }),
    ]);
    show();
    expect(await screen.findByText("Unpaid Kitchen")).toBeTruthy();
    expect(screen.queryByText("Closed Kitchen")).toBeNull();
    fireEvent.click(screen.getByRole("tab", { name: "History" }));
    expect(screen.getByText("Closed Kitchen")).toBeTruthy();
    expect(screen.getByText("Closed Kitchen could not take your order: the kitchen is closed.")).toBeTruthy();
    expect(screen.queryByText("Unpaid Kitchen")).toBeNull();
    expect(screen.queryByRole("button", { name: "Order again" })).toBeNull(); // only when the server allows it
  });

  it("marks an order that waits for the customer's choice, and only while it does", async () => {
    const change = { id: "c1", name: "Chapman", state: "waiting", text: "Chapman is sold out at Ofada Hub." };
    api.orders.list.mockResolvedValue([
      order("restaurant_accepted", { changes: [change] }), order("preparing", { id: "o2", restaurant_name: "Decided Kitchen", changes: [{ ...change, state: "removed" }] }),
    ]);
    show();
    const mark = await screen.findByText("Please choose"); // one of the two
    expect(mark.closest("a")!.getAttribute("href")).toBe("/orders/o1");
  });

  it("orders a finished one again from the list", async () => {
    api.orders.list.mockResolvedValue([order("completed", { actions: { reorder: true } })]);
    api.orders.reorderLines.mockResolvedValue({
      restaurant_id: "r1", restaurant_name: "Ofada Hub", vertical: "food", lines: [{ item_id: "ofada", quantity: 1, selections: [], notes: null }], missing: [],
    });
    show();
    fireEvent.click(await screen.findByRole("tab", { name: "History" }));
    fireEvent.click(await screen.findByRole("button", { name: "Order again" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/cart"));
    expect(api.orders.reorderLines).toHaveBeenCalledWith("o1");
  });

  it("keeps the list when it cannot be read again, and says so", async () => {
    const offline = new ApiError(0, "network_error", "We couldn't reach Yummy Chops. Check your connection and try again.");
    api.orders.list.mockRejectedValueOnce(offline);
    const qc = show();
    expect(await screen.findByText(offline.message)).toBeTruthy(); // nothing known yet: the error alone
    api.orders.list.mockResolvedValueOnce([order("preparing")]);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Ofada Hub")).toBeTruthy();
    expect(screen.queryByText(offline.message)).toBeNull();

    api.orders.list.mockRejectedValueOnce(offline);
    await act(() => qc.refetchQueries({ queryKey: ["orders"] }));
    expect(await screen.findByText(offline.message)).toBeTruthy();
    expect(screen.getByText(/^What you see here is from /)).toBeTruthy();
    expect(screen.getByText("Ofada Hub")).toBeTruthy();
  });

  it("shows the orders before the last 50 when somebody asks for them, in the history only", async () => {
    const all = [order("preparing"), ...Array.from({ length: 119 }, (_, i) => order("completed", { id: `p${i}`, restaurant_name: `Kitchen ${i}` }))];
    api.orders.list.mockImplementation(async (limit) => all.slice(0, limit));
    show();
    expect(await screen.findByText("Ofada Hub")).toBeTruthy();
    const more = () => screen.queryByRole("button", { name: "Show older orders" });
    expect(more()).toBeNull(); // what is under way is all there
    fireEvent.click(screen.getByRole("tab", { name: "History" }));
    expect(screen.getAllByText(/^Kitchen \d+$/)).toHaveLength(49);

    const offline = new ApiError(0, "network_error", "We couldn't reach Yummy Chops. Check your connection and try again.");
    api.orders.list.mockRejectedValueOnce(offline);
    fireEvent.click(more()!);
    expect((await screen.findByText(offline.message)).getAttribute("role")).toBe("alert"); // next to the button, and the list stays
    expect(screen.getAllByText(/^Kitchen \d+$/)).toHaveLength(49);
    fireEvent.click(more()!);
    expect(await screen.findByText("Kitchen 98")).toBeTruthy();
    expect(screen.getAllByText(/^Kitchen \d+$/)).toHaveLength(99); // each of them once
    expect(api.orders.list).toHaveBeenLastCalledWith(100);
    expect(more()).toBeNull();
    expect(screen.getByText("These are your last 100 orders.")).toBeTruthy(); // the server gives no more
  });

  it("offers no older orders when there are none", async () => {
    api.orders.list.mockResolvedValue([order("completed")]);
    show();
    fireEvent.click(await screen.findByRole("tab", { name: "History" }));
    expect(await screen.findByText("Ofada Hub")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Show older orders" })).toBeNull();
  });

  it("names a package by who it goes to", async () => {
    api.orders.list.mockResolvedValue([order("paid", {
      vertical: "parcel", restaurant_name: "Package delivery", progress: { step: 1, total_steps: 5, label: "Finding a rider" },
      parcel: { pickup: { area: "Ikeja", line1: "2 Test Street" }, dropoff: { name: "Ngozi Test", area: "Yaba", line1: "1 Test Street" } },
    })]);
    show();
    expect(await screen.findByText("Package to Ngozi Test")).toBeTruthy();
    expect(screen.getByText("Ikeja → Yaba")).toBeTruthy();
    expect(screen.getByText("Finding a rider")).toBeTruthy();
  });
});
