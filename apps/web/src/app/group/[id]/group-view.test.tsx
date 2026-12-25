import { ApiError, type GroupOrder } from "@gudmeal/api-client";
import { onlineManager, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const member = { is_host: false, me: false, ready: true, items: 1, items_kobo: 300_000 };
const share = { items_kobo: 300_000, status: "unpaid" as const, paid_by_host: false };
const ordered: GroupOrder = {
  id: "g1", code: "AB3K7P", status: "ordered", split_mode: "each", is_host: true, host_name: "Ada",
  restaurant: { id: "r1", name: "Jollof Junction" }, vertical: "food", fulfillment: "delivery", delivery_area: "Lekki Phase 1",
  members: [{ ...member, uid: "cust-1", name: "Ada", is_host: true, me: true }, { ...member, uid: "cust-2", name: "Bayo" }], max_members: 10,
  lines: [], estimated_items_kobo: 600_000, expires_at: "2026-12-25T15:00:00Z",
  order: {
    id: "o1", short_code: "GM12AB", status: "pending_payment", total_kobo: 750_000,
    breakdown: {
      subtotal_kobo: 600_000, delivery_fee_kobo: 100_000, service_fee_kobo: 50_000, small_order_fee_kobo: 0, vat_kobo: 0, discount_kobo: 0,
      total_kobo: 750_000, discount_funded_by: null, voucher_code: null,
    },
  },
  total_kobo: 750_000,
  shares: [{ ...share, uid: "cust-1", name: "Ada", me: true, amount_kobo: 375_000 }, { ...share, uid: "cust-2", name: "Bayo", me: false, amount_kobo: 375_000 }],
  my_share: { amount_kobo: 375_000, items_kobo: 300_000, status: "unpaid" }, paid_kobo: 0, remaining_kobo: 750_000,
  pay_by: "2026-12-25T13:30:00Z", can_pay: true, can_cover_rest: true, cancel_reason: null,
};
let group = ordered;
const payment = { provider: "paystack", reference: "YC-G-1", authorization_url: "https://checkout.test/share", amount_kobo: 375_000 };
const goTo = vi.fn();
const api = {
  groups: { get: vi.fn(async () => group), setReady: vi.fn(async (_id: string, _ready: boolean) => group), pay: vi.fn(async (_id: string, _key: string, _body: object) => ({ payment, group })) },
  orders: { checkout: vi.fn(async (_id: string, _key: string) => ({ ...payment, order_id: "o1", status: "pending_payment", authorization_url: "https://checkout.test/o1" })) },
  catalog: { restaurant: vi.fn() },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a> }));
vi.mock("@/components/item-dialog", () => ({ ItemDialog: () => null }));

const { GroupView } = await import("./group-view");

function show(over: Partial<GroupOrder> = {}) {
  group = { ...ordered, ...over };
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><GroupView id="g1" /></QueryClientProvider>);
  /** The next look at the group, as the page does by itself every few seconds. */
  return { lookAgain: () => act(() => qc.refetchQueries({ queryKey: ["group", "g1"] })) };
}

beforeEach(() => vi.stubGlobal("location", Object.assign(new URL("http://localhost:3000/group/g1"), { assign: goTo })));
afterEach(() => {
  cleanup();
  onlineManager.setOnline(true);
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("paying for a group order", () => {
  it("a share, and the rest of the bill, are paid on the payment page", async () => {
    show();
    const mine = await screen.findByRole("button", { name: "Pay my share · ₦3,750" });
    expect(screen.getByText("Card, bank transfer or USSD on a secure payment page")).toBeTruthy();
    expect(screen.queryByRole("radio")).toBeNull();
    expect(document.body.textContent).not.toMatch(/wallet|cash/i);
    fireEvent.click(mine);
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/share"));
    expect(api.groups.pay).toHaveBeenLastCalledWith("g1", expect.stringMatching(/^share-/), { cover_rest: false });

    fireEvent.click(screen.getByRole("button", { name: "Pay the rest · ₦7,500" }));
    await waitFor(() => expect(goTo).toHaveBeenCalledTimes(2));
    expect(api.groups.pay).toHaveBeenLastCalledWith("g1", expect.stringMatching(/^rest-/), { cover_rest: true });
  });

  it("a host who pays for everyone pays the whole order there", async () => {
    show({ split_mode: "host", order: { ...ordered.order!, status: "draft" }, can_pay: false, can_cover_rest: false });
    fireEvent.click(await screen.findByRole("button", { name: "Pay ₦7,500" }));
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/o1"));
    expect(api.orders.checkout).toHaveBeenCalledWith("o1", expect.stringMatching(/^checkout-/));
    expect(screen.getAllByText("Card, bank transfer or USSD on a secure payment page")).toHaveLength(1);
  });

  it("the host can still pay after leaving the payment page without paying", async () => {
    show({ split_mode: "host", can_pay: false, can_cover_rest: false }); // the order waits for its payment now
    expect(await screen.findByText("Waiting for the host to pay")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Pay ₦7,500" }));
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/o1"));
  });

  it("says at once that a payment did not go out, and does not open the payment page by itself later", async () => {
    const offline = new ApiError(0, "network_error", "We couldn't reach Yummy Chops. Check your connection and try again.");
    show();
    const mine = await screen.findByRole("button", { name: "Pay my share · ₦3,750" });
    onlineManager.setOnline(false); // the browser knows it
    api.groups.pay.mockRejectedValueOnce(offline);
    act(() => { mine.click(); mine.click(); }); // before anything is drawn in between
    expect(await screen.findByText(offline.message)).toBeTruthy();
    expect(mine).toHaveProperty("disabled", false);
    onlineManager.setOnline(true);
    await act(() => new Promise((later) => setTimeout(later, 20)));
    expect(api.groups.pay).toHaveBeenCalledTimes(1);
    expect(goTo).not.toHaveBeenCalled();
  });

  it("nor is a changed cart sent by itself later", async () => {
    const offline = new ApiError(0, "network_error", "We couldn't reach Yummy Chops. Check your connection and try again.");
    show({ status: "open", order: null });
    const ready = await screen.findByRole("switch", { name: "I'm done choosing" });
    onlineManager.setOnline(false);
    api.groups.setReady.mockRejectedValueOnce(offline);
    fireEvent.click(ready);
    expect(await screen.findByText(offline.message)).toBeTruthy();
    expect(ready).toHaveProperty("disabled", false);
  });
});

describe("following a group order", () => {
  const sent: Partial<GroupOrder> = { order: { ...ordered.order!, status: "submitted_to_restaurant" }, can_pay: false, can_cover_rest: false };

  it("says where the order is in the customer's words", async () => {
    show(sent);
    expect(await screen.findByText("Sent to Jollof Junction")).toBeTruthy();
    expect(screen.queryByText("New order")).toBeNull();
    expect(screen.queryByRole("button", { name: /^Pay/ })).toBeNull();
  });

  it("tells every member how far it is and when it arrives, as the server says it", async () => {
    vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-25T16:40:00Z") }); // 5:40 PM in Lagos
    const order = { ...ordered.order!, status: "restaurant_accepted" as const, progress: { step: 2, total_steps: 5, label: "Restaurant accepted" }, estimated_delivery_at: "2026-12-25T17:21:34.885038Z" };
    const over = { ...sent, is_host: false, order };
    const { lookAgain } = show(over);
    expect(await screen.findByText("Restaurant accepted")).toBeTruthy();
    expect(screen.getByText("6:21 PM").parentElement!.textContent).toBe("Arrives about 6:21 PM");
    expect(screen.queryByRole("link", { name: "Track the order" })).toBeNull(); // only the host may open the order itself

    group = { ...ordered, ...over, fulfillment: "pickup" }; // the host collects it
    await lookAgain();
    await waitFor(() => expect(screen.getByText("6:21 PM").parentElement!.textContent).toBe("Ready about 6:21 PM"));

    group = { ...ordered, ...over, order: { ...order, status: "cancelled", progress: { step: -1, total_steps: 5, label: "Cancelled" }, estimated_delivery_at: null } };
    await lookAgain();
    expect(await screen.findByText("Cancelled")).toBeTruthy();
    expect(screen.queryByText(/about/)).toBeNull();
  });

  it("stops asking once nothing can happen any more", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const wait = () => act(async () => { await vi.advanceTimersByTimeAsync(20_000); });
    show(sent);
    await wait();
    expect(api.groups.get.mock.calls.length).toBeGreaterThan(3);
    group = { ...ordered, ...sent, order: { ...ordered.order!, status: "completed" } };
    await wait();
    expect(await screen.findByText("Completed")).toBeTruthy();
    const asked = api.groups.get.mock.calls.length;
    await wait();
    expect(api.groups.get).toHaveBeenCalledTimes(asked);
    cleanup();
    show({ status: "expired", order: null });
    await wait();
    expect(api.groups.get).toHaveBeenCalledTimes(asked + 1);
  });

  it("goes on asking after its order was cancelled, until the group itself says why", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const order = { ...ordered.order!, status: "cancelled" as const };
    show({ order, can_pay: false, can_cover_rest: false });
    expect(await screen.findByText("Cancelled")).toBeTruthy();
    group = { ...ordered, status: "cancelled", order, cancel_reason: "Not everybody paid in time", can_pay: false, can_cover_rest: false };
    await act(async () => { await vi.advanceTimersByTimeAsync(6_000); });
    expect(await screen.findByText("Not everybody paid in time")).toBeTruthy();
  });

  it("keeps the page without a connection, and says so", async () => {
    const offline = new ApiError(0, "network_error", "We couldn't reach Yummy Chops. Check your connection and try again.");
    const { lookAgain } = show(sent);
    expect(await screen.findByText("Sent to Jollof Junction")).toBeTruthy();
    api.groups.get.mockRejectedValueOnce(offline);
    await lookAgain();
    expect(await screen.findByText(offline.message)).toBeTruthy();
    expect(screen.getByText("Sent to Jollof Junction")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.queryByText(offline.message)).toBeNull());
  });

  it("closes for somebody who is no longer in the group", async () => {
    const { lookAgain } = show(sent);
    expect(await screen.findByText("Sent to Jollof Junction")).toBeTruthy();
    api.groups.get.mockRejectedValueOnce(new ApiError(404, "not_found", "Group order not found"));
    await lookAgain();
    expect(await screen.findByText(/This group order isn't available/)).toBeTruthy();
    expect(screen.queryByText("Sent to Jollof Junction")).toBeNull();
  });
});
