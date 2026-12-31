import { ApiError, type Order } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

const order = (id: string, over: object) => ({
  id, short_code: id.toUpperCase(), vertical: "food", status: "preparing", restaurant_name: "Jollof Junction", customer_name: "Ada Obi", customer_id: "c1", channel: "web",
  created_at: "2026-12-26T12:00:00Z", breakdown: { total_kobo: 650_000 }, ...over,
}) as unknown as Order;
const router = { push: vi.fn(), replace: vi.fn() };
let asked = "";
const BOTH = [order("ap3yah", {}), order("pk9qwe", { vertical: "parcel", restaurant_name: "Tunde Bello" })];
const api = { admin: { orders: vi.fn(async (_status?: string, _more?: { before?: string; code?: string }) => BOTH) } };
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("next/navigation", () => ({ useRouter: () => router, useSearchParams: () => new URLSearchParams(asked) }));

const { default: OrdersPage } = await import("./page");
function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><OrdersPage /></QueryClientProvider>);
  return qc;
}

afterEach(() => { cleanup(); vi.clearAllMocks(); asked = ""; });

it("lists orders and packages with who they are from, each with a link that a keyboard reaches too", async () => {
  show();
  const link = await screen.findByRole("link", { name: "#AP3YAH" });
  expect(screen.getAllByRole("columnheader").map((th) => th.textContent)).toEqual(["Order", "Placed", "From", "Customer", "Channel", "Total", "Status"]);
  expect(link.getAttribute("href")).toBe("/orders/ap3yah");
  fireEvent.click(link); // the link goes there by itself: the row must not do it a second time
  expect(router.push).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("Tunde Bello"));
  expect(router.push.mock.calls).toEqual([["/orders/pk9qwe"]]);
});

it("names the way an order came in, and somebody without a name, in words", async () => {
  api.admin.orders.mockResolvedValueOnce(["web", "app", "ai_agent", "whatsapp"].map((channel) => order(channel, { channel, customer_name: channel === "app" ? "Ada Obi" : null })));
  show();
  await screen.findByRole("link", { name: "#WEB" });
  const rows = screen.getAllByRole("row").slice(1).map((tr) => [...tr.children].slice(3, 5).map((td) => td.textContent));
  expect(rows).toEqual([["No name", "Website"], ["Ada Obi", "App"], ["No name", "Yummy"], ["No name", "WhatsApp"]]);
});

it("finds an order by its code, however that was typed and whatever its status", async () => {
  asked = "status=preparing";
  show();
  await screen.findByRole("link", { name: "#PK9QWE" });
  const field = screen.getByLabelText("Find an order");
  fireEvent.change(field, { target: { value: " #AP3 YAH " } });
  api.admin.orders.mockResolvedValueOnce([order("ap3yah", { status: "completed" })]);
  fireEvent.click(screen.getByRole("button", { name: "Search" }));
  await waitFor(() => expect(screen.queryByRole("link", { name: "#PK9QWE" })).toBeNull());
  expect(await screen.findByRole("link", { name: "#AP3YAH" })).toBeTruthy();
  expect(api.admin.orders.mock.calls.at(-1)).toEqual([undefined, { code: "AP3YAH" }]);

  api.admin.orders.mockResolvedValueOnce([]);
  fireEvent.change(field, { target: { value: "XXXXXX" } });
  fireEvent.submit(field);
  expect(await screen.findByText("No order with the code XXXXXX")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Back to the list" }));
  expect(await screen.findByRole("link", { name: "#PK9QWE" })).toBeTruthy();
});

it("says that these are only the newest ones, and shows older ones when asked", async () => {
  const many = Array.from({ length: 200 }, (_, n) => order(`o${n}`, { created_at: new Date(Date.UTC(2026, 11, 26, 12, 0, -n)).toISOString() }));
  api.admin.orders.mockResolvedValueOnce(many);
  show();
  expect(await screen.findByText("These are the newest 200.")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Show older orders" }));
  expect(await screen.findByRole("link", { name: "#AP3YAH" })).toBeTruthy();
  expect(api.admin.orders.mock.calls).toEqual([[undefined], [undefined, { before: many.at(-1)!.created_at }]]);
  expect(screen.getByText("There are no older ones.")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Show older orders" })).toBeNull();
});

it("shows those of one status, and can be asked for again when it can't be read", async () => {
  asked = "status=preparing";
  api.admin.orders.mockRejectedValueOnce(new ApiError(503, "unavailable", "The orders are not there right now"));
  show();
  expect(await screen.findByText("The orders are not there right now")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("link", { name: "#AP3YAH" })).toBeTruthy();
  expect(api.admin.orders.mock.calls).toEqual([["preparing"], ["preparing"]]);
  fireEvent.change(screen.getByLabelText("Status"), { target: { value: "completed" } });
  expect(router.replace.mock.calls).toEqual([["/orders?status=completed"]]);
});

it("keeps the orders on the screen when a later look fails, and says that they may be old", async () => {
  const qc = show();
  expect(await screen.findByRole("link", { name: "#AP3YAH" })).toBeTruthy();
  api.admin.orders.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
  await act(() => qc.refetchQueries({ queryKey: ["admin-orders"] }));
  expect((await screen.findByRole("status")).textContent).toBe("This list can't be checked right now. Trying again…");
  expect(screen.getByRole("link", { name: "#AP3YAH" })).toBeTruthy();
  await act(() => qc.refetchQueries({ queryKey: ["admin-orders"] }));
  await waitFor(() => expect(screen.queryByRole("status")).toBeNull());
});
