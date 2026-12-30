import { ApiError, type GroupOrder } from "@gudmeal/api-client";
import { onlineManager, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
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
  me: { profile: vi.fn(async (): Promise<object> => ({ if_unavailable: "ask" })) },
  groups: { cancel: vi.fn(async (_id: string) => group), removeMember: vi.fn(async (_id: string, _uid: string) => ({ left: true })), checkout: vi.fn(async (_id: string, _key: string, _body: object) => group), get: vi.fn(async () => group), setReady: vi.fn(async (_id: string, _ready: boolean) => group), pay: vi.fn(async (_id: string, _key: string, _body: object) => ({ payment, group })) },
  orders: {
    checkout: vi.fn(async (_id: string, _key: string) => ({ ...payment, order_id: "o1", status: "pending_payment", authorization_url: "https://checkout.test/o1" })),
    refunds: vi.fn(async (_id: string): Promise<object[]> => []),
  },
  catalog: { restaurant: vi.fn(async (): Promise<object> => ({ sections: [], option_groups: {} })) },
};
const offline = new ApiError(0, "network_error", "We couldn't reach Yummy Chops. Check your connection and try again.");
vi.mock("@/lib/api", () => ({ useApi: () => api }));
const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a> }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: { uid: "cust-1", phoneNumber: null } }) }));
vi.mock("@/components/item-dialog", () => ({
  ItemDialog: ({ allergies, onClose }: { allergies: { value: string; onChange: (text: string) => void }; onClose: () => void }) => (
    <><input aria-label="Allergies" value={allergies.value} onChange={(e) => allergies.onChange(e.target.value)} /><button onClick={onClose}>Close</button></>
  ),
}));

const { GroupView } = await import("./group-view");
/** For the first page of all, and for what comes only after two answers, on a computer with a lot to do. */
const patient = { timeout: 8000 };

function show(over: Partial<GroupOrder> = {}) {
  group = { ...ordered, ...over };
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><GroupView id="g1" /></QueryClientProvider>);
  /** The next look at the group, as the page does by itself every few seconds. */
  return { qc, lookAgain: () => act(() => qc.refetchQueries({ queryKey: ["group", "g1"] })) };
}

beforeEach(() => {
  vi.stubGlobal("location", Object.assign(new URL("http://localhost:3000/group/g1"), { assign: goTo }));
  api.orders.refunds.mockResolvedValue([]);
});
afterEach(() => {
  cleanup();
  window.localStorage.clear();
  onlineManager.setOnline(true);
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("paying for a group order", () => {
  it("a share, and the rest of the bill, are paid on the payment page", async () => {
    show();
    const mine = await screen.findByRole("button", { name: "Pay my share · ₦3,750" }, patient);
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
    show({ status: "open", order: null });
    const ready = await screen.findByRole("switch", { name: "I'm done choosing" });
    onlineManager.setOnline(false);
    api.groups.setReady.mockRejectedValueOnce(offline);
    fireEvent.click(ready);
    expect(await screen.findByText(offline.message)).toBeTruthy();
    expect(ready).toHaveProperty("disabled", false);
  });
});

describe("before the group's order is placed", () => {
  const choosing: Partial<GroupOrder> = { status: "open", order: null, can_pay: false, can_cover_rest: false, shares: [], my_share: null, lines: [{
    id: "l1", member_uid: "cust-1", member: "Ada", item_id: "jollof", name: "Jollof", quantity: 1, selections: [], options: [], notes: null, line_total_kobo: 300_000, problem: null,
  }] };
  const place = () => screen.getByRole("button", { name: "Place group order" });

  it("the host decides for everybody what happens if something is sold out; it is only sent when it was changed", async () => {
    show(choosing);
    const ask = await screen.findByRole<HTMLInputElement>("radio", { name: "Ask me" }, patient);
    expect(ask.checked).toBe(true); // as the last time
    expect(screen.getByText("This counts for everyone in the group.")).toBeTruthy();
    api.groups.checkout.mockRejectedValueOnce(new ApiError(409, "item_unavailable", "Only 3 left of Chapman", { item_id: "chapman", left: 3 }));
    fireEvent.click(place());
    expect(await screen.findByText("Only 3 left of Chapman", undefined, patient)).toBeTruthy();
    expect(api.groups.checkout).toHaveBeenLastCalledWith("g1", expect.stringMatching(/^group-/), { voucher_code: undefined, if_unavailable: undefined });

    fireEvent.click(screen.getByRole("radio", { name: "Take it off and refund me" }));
    act(() => { place().click(); place().click(); });
    await waitFor(() => expect(api.groups.checkout).toHaveBeenCalledTimes(2), patient);
    expect(api.groups.checkout).toHaveBeenLastCalledWith("g1", expect.stringMatching(/^group-/), { voucher_code: undefined, if_unavailable: "remove" });
    expect(api.groups.checkout.mock.calls[1]![1]).not.toBe(api.groups.checkout.mock.calls[0]![1]); // another request
  });

  it("once it is placed the host sees that, and the bill with the button to pay, not the end of a shorter page", async () => {
    const toView = vi.fn();
    Element.prototype.scrollIntoView = toView;
    show({ ...choosing, split_mode: "host" });
    await screen.findByRole("button", { name: "Place group order" }, patient);
    expect(toView).not.toHaveBeenCalled();
    api.groups.checkout.mockImplementationOnce(async () => (group = { ...ordered, split_mode: "host", can_pay: false, can_cover_rest: false }));
    fireEvent.click(place());
    const pay = await screen.findByRole("button", { name: "Pay ₦7,500" }, patient);
    expect(screen.getByRole("status").textContent).toBe("The order is placed. Jollof Junction gets it once you have paid.");
    await waitFor(() => expect(toView).toHaveBeenCalledTimes(1));
    expect((toView.mock.contexts[0] as HTMLElement).contains(pay)).toBe(true);
    Reflect.deleteProperty(Element.prototype, "scrollIntoView");
  });

  it("asks before the host cancels it for everybody", async () => {
    show(choosing);
    const press = async () => fireEvent.click(await screen.findByRole("button", { name: "Cancel group order" }, patient));
    await press();
    expect(screen.getByRole("dialog", { name: "Cancel it for everybody?" }).textContent).toContain("What they chose is lost.");
    fireEvent.click(screen.getByRole("button", { name: "Keep it" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(api.groups.cancel).not.toHaveBeenCalled();
    await press();
    api.groups.cancel.mockRejectedValueOnce(offline);
    fireEvent.click(screen.getByRole("button", { name: "Yes, cancel it" }));
    expect((await within(screen.getByRole("dialog")).findByRole("alert")).textContent).toBe(offline.message);
    api.groups.cancel.mockImplementationOnce(async () => (group = { ...group, status: "cancelled", cancel_reason: "Cancelled by the host" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, cancel it" }));
    expect(await screen.findByText("Cancelled by the host")).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("asks before somebody leaves with what they chose", async () => {
    show({ ...choosing, is_host: false });
    fireEvent.click(await screen.findByRole("button", { name: "Leave this group order" }, patient));
    expect(api.groups.removeMember).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog", { name: "Leave this group order?" }).textContent).toContain("What you chose is taken out of it.");
    fireEvent.click(screen.getByRole("button", { name: "Yes, leave" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/group"));
    expect(api.groups.removeMember).toHaveBeenCalledWith("g1", "cust-1");
  });

  it("a group that collects its order gives the shop a number, which most vouchers need as well", async () => {
    show({ ...choosing, fulfillment: "pickup" });
    const number = await screen.findByLabelText<HTMLInputElement>("Your phone number", undefined, patient);
    fireEvent.change(number, { target: { value: "0803 000" } });
    expect(screen.getByRole("alert").textContent).toContain("Enter a Nigerian phone number");
    fireEvent.change(number, { target: { value: "0803 000 0009" } });
    expect(screen.queryByRole("alert")).toBeNull();
    fireEvent.change(screen.getByLabelText("Voucher (optional)"), { target: { value: "hello" } });
    fireEvent.click(place());
    await waitFor(() => expect(api.groups.checkout).toHaveBeenCalledTimes(1), patient);
    expect(api.groups.checkout.mock.calls[0]![2]).toEqual({ voucher_code: "hello", contact_phone: "+2348030000009" });
    cleanup();
    show({ ...choosing, fulfillment: "pickup" }); // the next time it is filled in
    expect((await screen.findByLabelText<HTMLInputElement>("Your phone number", undefined, patient)).value).toBe("+2348030000009");
    cleanup();
    show(choosing); // a delivery has its number with the address
    await screen.findByRole("button", { name: "Place group order" }, patient);
    expect(screen.queryByLabelText("Your phone number")).toBeNull();
  });

  it("what somebody is allergic to is filled in for their next dish", async () => {
    api.catalog.restaurant.mockResolvedValue({
      option_groups: {}, sections: [{ category: { id: "c", name: "Mains" }, items: [{ id: "chapman", name: "Chapman", price_kobo: 250_000, is_available: true }] }],
    });
    const mine = choosing.lines![0]!;
    show({ ...choosing, lines: [
      { ...mine, id: "l0", member_uid: "cust-2", member: "Bayo", notes: "Allergies: fish" }, { ...mine, notes: "Allergies: peanuts · less pepper" },
    ] });
    const open = async () => {
      fireEvent.click(await screen.findByRole("button", { name: /Add Chapman/ }, patient));
      return screen.getByLabelText<HTMLInputElement>("Allergies");
    };
    const field = await open();
    expect(field.value).toBe("peanuts"); // theirs, not their friend's
    fireEvent.change(field, { target: { value: "peanuts, egg" } });
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect((await open()).value).toBe("peanuts, egg");
  });

  it("friends are not asked, and nobody is when the server does not know it", async () => {
    show({ ...choosing, is_host: false });
    expect(await screen.findByRole("button", { name: "Leave this group order" })).toBeTruthy();
    expect(screen.queryByText("If something is sold out")).toBeNull();
    expect(api.me.profile).not.toHaveBeenCalled();
    cleanup();
    api.me.profile.mockResolvedValueOnce({});
    show(choosing);
    await screen.findByRole("button", { name: "Place group order" });
    await waitFor(() => expect(api.me.profile).toHaveBeenCalled());
    expect(screen.queryByText("If something is sold out")).toBeNull();
  });

  it("the menu can be asked for again when it could not be read, also when the browser says that it is offline", async () => {
    onlineManager.setOnline(false);
    api.catalog.restaurant.mockRejectedValueOnce(offline);
    show(choosing);
    expect(await screen.findByText(offline.message, undefined, patient)).toBeTruthy();
    api.catalog.restaurant.mockResolvedValue({
      option_groups: {}, sections: [{ category: { id: "c", name: "Mains" }, items: [{ id: "chapman", name: "Chapman", price_kobo: 250_000, is_available: true }] }],
    });
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("button", { name: /Chapman/ }, patient)).toBeTruthy();
    expect(screen.queryByText(offline.message)).toBeNull();
  });
});

describe("a change while the page reads the group", () => {
  it("is not taken back by an answer that does not know of it yet", async () => {
    const mine = { ...ordered.members[0]!, ready: false };
    const { qc } = show({ status: "open", order: null, shares: [], my_share: null, can_pay: false, can_cover_rest: false, members: [mine, ordered.members[1]!] });
    const ready = await screen.findByRole<HTMLInputElement>("switch", { name: "I'm done choosing" }, patient);
    let answer: (old: GroupOrder) => void = () => undefined;
    api.groups.get.mockImplementationOnce(() => new Promise((done) => { answer = done; }));
    const old = group;
    void qc.refetchQueries({ queryKey: ["group", "g1"] });
    await waitFor(() => expect(api.groups.get).toHaveBeenCalledTimes(2));
    group = { ...old, members: [{ ...mine, ready: true }, ordered.members[1]!] };
    fireEvent.click(ready);
    await waitFor(() => expect(ready.checked).toBe(true));
    await act(async () => { answer(old); await new Promise((later) => setTimeout(later, 20)); });
    expect(ready.checked).toBe(true);
  });
});

describe("the menu of a group order", () => {
  it("says what is sold out and what is nearly gone, and is read again every two minutes while friends choose", async () => {
    vi.useFakeTimers();
    const menu = (...items: object[]) => ({ option_groups: {}, sections: [{ category: { id: "c", name: "Mains" }, items }] });
    const chapman = { id: "chapman", name: "Chapman", price_kobo: 250_000, is_available: true }, suya = { id: "suya", name: "Suya", price_kobo: 450_000, is_available: true };
    api.catalog.restaurant.mockResolvedValue(menu(chapman, suya));
    show({ status: "open", order: null, shares: [], my_share: null, can_pay: false, can_cover_rest: false });
    await act(() => vi.advanceTimersByTimeAsync(100));
    const dish = (name: RegExp) => screen.getByRole<HTMLButtonElement>("button", { name });
    expect([dish(/Chapman/).disabled, dish(/Suya/).disabled]).toEqual([false, false]);
    expect(screen.queryByText(/Sold out|left/)).toBeNull();
    api.catalog.restaurant.mockResolvedValue(menu({ ...chapman, is_available: false }, { ...suya, stock_left: 3 }));
    await act(() => vi.advanceTimersByTimeAsync(120_000));
    expect(dish(/Chapman/).textContent).toContain("Sold out");
    expect(dish(/Suya/).textContent).toContain("Only 3 left");
    expect([dish(/Chapman/).disabled, dish(/Suya/).disabled]).toEqual([true, false]);
  });
});

describe("when something is wrong with paying", () => {
  it("a blocked account hears why, and can write to our team", async () => {
    show();
    const text = "Your account can't place orders right now. Please write to us under Help, or to customercare@yummy247.com.";
    api.groups.pay.mockRejectedValueOnce(new ApiError(403, "account_blocked", text));
    fireEvent.click(await screen.findByRole("button", { name: "Pay my share · ₦3,750" }));
    expect(await screen.findByText(text)).toBeTruthy();
    expect(screen.getByRole("link", { name: "Write to Support" }).getAttribute("href")).toBe("/support");
  });

  const off: Partial<GroupOrder> = {
    is_host: false, status: "cancelled", cancel_reason: "Not everybody paid in time", can_pay: false, can_cover_rest: false,
    order: { ...ordered.order!, status: "cancelled" }, my_share: { ...ordered.my_share!, status: "paid" },
  };
  const paidShare = { ...share, uid: "cust-2", name: "Bayo", me: true, amount_kobo: 375_000, status: "paid" as const };

  it("a friend who paid sees here what comes back, because only the host can open the order", async () => {
    api.orders.refunds.mockResolvedValue([{ id: "rf1", amount_kobo: 375_000, status: "needs_details", text: "Your bank did not take it back. Add your bank details." }]);
    show({ ...off, shares: [paidShare] });
    expect(await screen.findByRole("heading", { name: "Refund of ₦3,750" }, patient)).toBeTruthy();
    expect(screen.getByText("Your bank did not take it back. Add your bank details.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Add bank details" })).toBeTruthy();
    expect(api.orders.refunds).toHaveBeenCalledWith("o1");
  });

  it("so does whoever paid too late, although their share says that it is not paid", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    api.orders.refunds.mockResolvedValue([]); // the refund is written a moment after the payment
    show({ ...off, shares: [{ ...paidShare, status: "unpaid" }], my_share: { ...ordered.my_share!, status: "unpaid" } });
    expect(await screen.findByText("Not everybody paid in time", undefined, patient)).toBeTruthy();
    await waitFor(() => expect(api.orders.refunds).toHaveBeenCalledWith("o1"));
    expect(screen.queryByRole("heading", { name: /^Refund/ })).toBeNull();
    api.orders.refunds.mockResolvedValue([{ id: "rf1", amount_kobo: 375_000, status: "needs_details", text: "Your bank did not take it back. Add your bank details." }]);
    await act(async () => { await vi.advanceTimersByTimeAsync(6_000); });
    expect(await screen.findByRole("heading", { name: "Refund of ₦3,750" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Add bank details" })).toBeTruthy();
  });

  it("and whoever paid for a share that the host had paid already, while the order goes on", async () => {
    api.orders.refunds.mockResolvedValue([{ id: "rf1", amount_kobo: 375_000, status: "on_the_way", text: "It is on its way to the card you paid with." }]);
    show({ is_host: false, can_pay: false, can_cover_rest: false, order: { ...ordered.order!, status: "preparing" }, shares: [{ ...paidShare, paid_by_host: true }] });
    expect(await screen.findByRole("heading", { name: "Refund of ₦3,750" }, patient)).toBeTruthy();
  });

  it("whoever paid nothing themselves reads nothing about money that comes back", async () => {
    api.orders.refunds.mockRejectedValue(new ApiError(404, "not_found", "Order not found"));
    show({ ...off, shares: [{ ...paidShare, paid_by_host: true }] });
    expect(await screen.findByText("Not everybody paid in time")).toBeTruthy();
    await waitFor(() => expect(api.orders.refunds).toHaveBeenCalled());
    await act(() => new Promise((later) => setTimeout(later, 20)));
    expect(screen.queryByText(/refund|not found/i)).toBeNull();
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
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
