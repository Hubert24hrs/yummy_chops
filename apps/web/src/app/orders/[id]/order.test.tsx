import { ApiError } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider, onlineManager } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// jsdom has no <dialog> methods; the shared Dialog calls them.
HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };

const goTo = vi.fn();
const push = vi.fn();
/** An answer from before the reliable orders: no `actions`, `rider`, `waiting` and so on. */
const base = {
  id: "o1", short_code: "PAY123", status: "pending_payment", vertical: "food", restaurant_name: "Ofada Hub", restaurant_id: "r1", fulfillment: "delivery",
  lines: [{ item_id: "ofada", quantity: 1, name: "Ofada rice", line_total_kobo: 350_000, selection_labels: [], notes: null }],
  breakdown: { subtotal_kobo: 350_000, delivery_fee_kobo: 80_000, service_fee_kobo: 20_000, small_order_fee_kobo: 0, vat_kobo: 0, discount_kobo: 0, total_kobo: 450_000 },
  payment: { provider: null as string | null, reference: null as string | null, status: "unpaid", paid_at: null as string | null },
  progress: { step: 0, total_steps: 5, label: "Awaiting payment" }, delivery_address: null, refund_total_kobo: 0, reviewed: false,
  scheduled_for: null, estimated_delivery_at: null, created_at: "2026-12-25T12:00:00Z", completed_at: null,
};
const paid = { provider: "paystack", reference: "ref", status: "paid", paid_at: "2026-12-25T12:01:00Z" };
const progress = (step: number, label: string) => ({ step, total_steps: 5, label });
const nothing = { pay: false, cancel: false, edit_instructions: false, reorder: false, review: false, report_problem: true, not_received: false };
const cooking = {
  status: "preparing", payment: paid, progress: progress(2, "Preparing your food"), actions: { ...nothing },
  estimated_delivery_at: "2026-12-25T13:20:00Z", promised_delivery_at: "2026-12-25T13:05:00Z", late: false,
};
const onTheWay = {
  ...cooking, status: "in_transit", progress: progress(3, "On the way to you"),
  rider: { name: "Musa Test", phone: "+2348000000001", vehicle: "motorcycle" },
};
const position = {
  order_id: "o1", status: "picked_up", rider_name: "Musa Test", rider_location: { lat: 6.45, lng: 3.47 }, eta_minutes: 12, eta_source: "google",
  updated_at: "2026-12-25T12:29:00Z", route_polyline: null, pickup_location: { lat: 6.44, lng: 3.46 }, dropoff_location: { lat: 6.46, lng: 3.48 },
};
const completed = { ...cooking, status: "completed", progress: progress(5, "Completed") };
const address = { line1: "1 Test Street", area: "Yaba", location: { lat: 6.5, lng: 3.38 }, instructions: "Blue gate", contact_phone: "+2348000000002" };
const waybill = {
  origin_city_name: "Lagos", destination_city_name: "Enugu", origin_hub_name: "Test Hub Lagos", destination_hub_name: "Test Hub Enugu", tracking_code: "WB-1",
  recipient: { name: "Chidi Test", phone: "+2348000000004" }, last_mile: "hub", first_mile: "dropoff", stops: [], events: [], weight_kg: 2, description: "Books",
};
/** Something is sold out, and the customer has eight minutes to choose. */
const question = {
  id: "c1", item_id: "chapman", name: "Chapman", options: [], quantity: 2, allergies: [], note: "The mix is finished", state: "waiting",
  asked_at: "2026-12-25T12:29:00Z", answer_by: "2026-12-25T12:38:00Z", answered_at: null, answered_by: null, refund_kobo: 0, replacement: null,
  text: "Chapman is sold out at Ofada Hub.", choices: [{ answer: "remove", refund_kobo: 526_875 }, { answer: "cancel_order", refund_kobo: 1_772_000 }],
};
const refund = { id: "rf1", amount_kobo: 526_875, status: "on_the_way", text: "It is on its way to the card you paid with.", destination: "card", parts: [], requested_at: "2026-12-25T12:31:00Z", completed_at: null };
const parcel = {
  size: "small", category: "documents", description: "Papers",
  pickup: { name: "Ada Test", phone: "+2348000000003", line1: "2 Test Street", area: "Ikeja" },
  dropoff: { name: "Ngozi Test", phone: "+2348000000002", line1: "1 Test Street", area: "Yaba" },
};
/** What the shop still sells of the order. */
const stillSold = { restaurant_id: "r1", restaurant_name: "Ofada Hub", vertical: "food", lines: [{ item_id: "ofada", quantity: 2, selections: [], notes: null }], missing: ["Chapman"] };
const refused = (code: string, message: string) => new ApiError(409, code, message);
const offline = new ApiError(0, "network_error", "We couldn't reach Yummy Chops. Check your connection and try again.");

let order: object = base;
const api = {
  orders: {
    get: vi.fn(async (_id: string) => order), codes: vi.fn(async () => ({ delivery_code: "1234", pickup_code: "5678" })),
    tracking: vi.fn(async (): Promise<object> => position), events: vi.fn(async (): Promise<object[]> => []),
    checkout: vi.fn(async (_id: string, _key: string) => ({
      order_id: "o1", status: "pending_payment", provider: "paystack", reference: "ref-2", authorization_url: "https://checkout.test/o1",
      amount_kobo: 450_000, payment_status: "pending",
    })),
    cancel: vi.fn(), updateInstructions: vi.fn(), dispute: vi.fn(), review: vi.fn(), reorderLines: vi.fn(),
    refunds: vi.fn(async (_id: string): Promise<object[]> => []), answerChange: vi.fn(), photo: vi.fn(),
  },
  support: { mine: vi.fn(async (_role: string): Promise<object[]> => []) },
  me: { notifications: vi.fn(async (_app: string): Promise<object[]> => []), readNotifications: vi.fn(async (_ids: string[], _app: string) => ({ unread: 0 })) },
};
const menu = {
  restaurant: { id: "r1", name: "Ofada Hub" }, option_groups: {},
  sections: [{ category: {}, items: [{ id: "ofada", name: "Ofada rice", price_kobo: 360_000, is_available: true, option_group_ids: [] }] }],
};
vi.mock("@/lib/api", () => ({ useApi: () => api, publicApi: { catalog: { restaurant: async () => menu } } }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: { uid: "u1", isAnonymous: true }, isGuest: true, loading: false }) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn() }), usePathname: () => "/orders/o1" }));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a> }));

const { default: OrderPage } = await import("./page");
const { CartProvider, STORAGE_KEY } = await import("@/lib/cart");

/** A promise React's `use` reads at once (as Next.js passes already-known route params), so nothing suspends. */
const known = <T,>(value: T) => Object.assign(Promise.resolve(value), { status: "fulfilled", value });
async function show(over: object) {
  order = { ...base, ...over };
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  await act(async () => {
    render(
      <QueryClientProvider client={qc}>
        <CartProvider><Suspense><OrderPage params={known({ id: "o1" })} /></Suspense></CartProvider>
      </QueryClientProvider>,
    );
  });
  /** The next look at the order, as the page does by itself every few seconds. */
  return { lookAgain: (next: object = {}) => { order = { ...order, ...next }; return act(() => qc.refetchQueries({ queryKey: ["order", "o1"] })); } };
}
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const noButton = (name: string | RegExp) => expect(screen.queryByRole("button", { name })).toBeNull();
const inCart = () => (JSON.parse(window.localStorage.getItem(STORAGE_KEY)!) as { items: object[] }).items;
/** Both clicks come before React has drawn anything in between. */
const pressTwice = (el: HTMLElement) => act(() => { el.click(); el.click(); });

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-25T12:30:00Z") }); // 1:30 PM in Lagos
  vi.stubGlobal("location", Object.assign(new URL("http://localhost:3000/orders/o1"), { assign: goTo }));
  window.localStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.resetAllMocks();
  api.orders.get.mockImplementation(async () => order);
  api.orders.codes.mockImplementation(async () => ({ delivery_code: "1234", pickup_code: "5678" }));
  api.orders.tracking.mockImplementation(async () => position);
  api.orders.events.mockImplementation(async () => []);
  api.orders.refunds.mockImplementation(async () => []);
  api.support.mine.mockImplementation(async () => []);
  api.me.notifications.mockImplementation(async () => []);
  api.me.readNotifications.mockImplementation(async () => ({ unread: 0 }));
  api.orders.checkout.mockImplementation(async () => ({
    order_id: "o1", status: "pending_payment", provider: "paystack", reference: "ref-2", authorization_url: "https://checkout.test/o1",
    amount_kobo: 450_000, payment_status: "pending",
  }));
});

describe("the order page and paying", () => {
  it("an order that is not paid yet can still be paid on the payment page", async () => {
    await show({ actions: { ...nothing, pay: true } });
    expect(await screen.findByText("Payment hasn't been completed for this order yet.")).toBeTruthy();
    expect(api.orders.codes).not.toHaveBeenCalled(); // the delivery code comes with the payment

    api.orders.checkout.mockRejectedValueOnce(new ApiError(503, "error", "The payment page is not available for a moment"));
    fireEvent.click(button("Complete payment"));
    expect(await screen.findByText("The payment page is not available for a moment")).toBeTruthy();
    expect(goTo).not.toHaveBeenCalled();

    pressTwice(button("Complete payment"));
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/o1"));
    expect(api.orders.checkout).toHaveBeenLastCalledWith("o1", expect.stringMatching(/^checkout-/));
    expect(api.orders.checkout).toHaveBeenCalledTimes(2); // the refused one, and one for two quick presses
    expect(document.body.textContent).not.toMatch(/wallet|pay on delivery|cash/i);
  });

  it("so can an order that was placed and never got to the payment page", async () => {
    await show({ status: "draft", progress: progress(0, "Draft"), actions: { ...nothing, pay: true, cancel: true } });
    fireEvent.click(await screen.findByRole("button", { name: "Complete payment" }));
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/o1"));
  });

  it("a group order that everybody pays a share of is not paid here", async () => {
    await show({ actions: nothing, group_order_id: "g1" });
    expect(await screen.findByText("Waiting for everyone to pay their share")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Open the group order" }).getAttribute("href")).toBe("/group/g1");
    noButton("Complete payment");
  });

  it("a paid order shows its delivery code and no way to pay again", async () => {
    await show(cooking);
    expect(await screen.findByText("1234")).toBeTruthy();
    noButton("Complete payment");
    expect(document.body.textContent).not.toMatch(/wallet|pay on delivery|cash/i);
  });

  it("says when the delivery code could not be read, and reads it again", async () => {
    api.orders.codes.mockRejectedValueOnce(offline);
    await show(cooking);
    expect(await screen.findByText(offline.message)).toBeTruthy();
    fireEvent.click(button("Try again"));
    expect(await screen.findByText("1234")).toBeTruthy();
  });

  it("a blocked account hears it in the server's words, with the way to our team", async () => {
    await show({ actions: { ...nothing, pay: true } });
    api.orders.checkout.mockRejectedValue(new ApiError(403, "account_blocked", "Your account can't place orders right now. Please write to us under Help."));
    fireEvent.click(await screen.findByRole("button", { name: "Complete payment" }));
    expect(await screen.findByText("Your account can't place orders right now. Please write to us under Help.")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Write to Support" }).getAttribute("href")).toBe("/support");
    expect(goTo).not.toHaveBeenCalled();
  });

  it("nobody pays for what was sold out in the meantime: the rest can be ordered again without it", async () => {
    const text = "Chapman is sold out at Ofada Hub now. Please order again without it.";
    await show({ actions: { ...nothing, pay: true } });
    noButton("Order again");
    api.orders.checkout.mockRejectedValue(new ApiError(409, "no_longer_available", text, { items: ["Chapman"] }));
    fireEvent.click(await screen.findByRole("button", { name: "Complete payment" }));
    expect(await screen.findByText(text)).toBeTruthy();
    noButton("Back to the cart"); // the cart it came from is empty by now
    expect(goTo).not.toHaveBeenCalled();

    api.orders.reorderLines.mockResolvedValue(stillSold);
    fireEvent.click(button("Order again"));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/cart"));
    expect(inCart()).toEqual([expect.objectContaining({ item_id: "ofada", quantity: 2 })]);
  });

  it("a shop that takes no orders now has nothing to order again", async () => {
    await show({ actions: { ...nothing, pay: true } });
    api.orders.checkout.mockRejectedValue(new ApiError(409, "no_longer_available", "Ofada Hub is not taking orders right now.", { items: [] }));
    fireEvent.click(await screen.findByRole("button", { name: "Complete payment" }));
    expect(await screen.findByText("Ofada Hub is not taking orders right now.")).toBeTruthy();
    noButton("Order again");
  });
});

/** What is above and what is below, in the order in which it is read. */
const before = (first: HTMLElement, second: HTMLElement) => Boolean(first.compareDocumentPosition(second) & Node.DOCUMENT_POSITION_FOLLOWING);

describe("money that comes back", () => {
  it("has a card for each refund right under the status, with the server's words", async () => {
    api.orders.refunds.mockResolvedValue([refund, { ...refund, id: "rf2", amount_kobo: 80_000, status: "paid_back", text: "It is back on your card." }]);
    await show({ status: "refunded", payment: { ...paid, status: "refunded" }, refund_total_kobo: 606_875, progress: progress(-1, "Refunded") });
    const first = await screen.findByRole("heading", { name: "Refund of ₦5,268.75" });
    expect(before(screen.getByRole("heading", { level: 1 }), first)).toBe(true);
    expect(before(first, screen.getByRole("heading", { name: "What happened" }))).toBe(true);
    expect(screen.getByText("It is on its way to the card you paid with.")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Refund of ₦800" })).toBeTruthy();
    expect(screen.getByText("It is back on your card.")).toBeTruthy();
    expect(api.orders.refunds).toHaveBeenCalledWith("o1");
    expect(document.body.textContent).not.toMatch(/wallet|working day|\d days/i); // no promise of our own
  });

  it("says what the bank took back of an order that was delivered long ago", async () => {
    const text = "Paid back on 25 December to the card you paid with. Your bank can take up to 10 working days to show it.";
    api.orders.refunds.mockResolvedValue([{ ...refund, amount_kobo: 450_000, status: "paid_back", text, completed_at: "2026-12-25T12:32:00Z" }]);
    await show({ ...completed, refund_total_kobo: 450_000 }); // the order itself stays as it is
    const card = await screen.findByRole("heading", { name: "Refund of ₦4,500" });
    expect(before(screen.getByRole("heading", { level: 1 }), card)).toBe(true);
    expect(screen.getByText(text)).toBeTruthy();
    expect(screen.getByText("Paid back")).toBeTruthy();
    noButton("Add bank details");
  });

  it("is not asked about before anything was paid", async () => {
    await show({ actions: { ...nothing, pay: true } });
    await screen.findByRole("button", { name: "Complete payment" });
    expect(api.orders.refunds).not.toHaveBeenCalled();
  });

  it("also for whoever paid when the order was called off already: it is looked for again", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true, now: new Date("2026-12-25T12:30:00Z") });
    await show({ status: "cancelled", progress: progress(-1, "Cancelled"), cancellation: { by: "system", text: "Not paid in time" }, actions: { ...nothing } });
    expect(await screen.findByText("Not paid in time")).toBeTruthy();
    expect(screen.queryByRole("heading", { name: /^Refund/ })).toBeNull();
    api.orders.refunds.mockResolvedValue([{ ...refund, amount_kobo: 450_000 }]); // the server has written it meanwhile
    await act(async () => { await vi.advanceTimersByTimeAsync(6_000); });
    expect(await screen.findByRole("heading", { name: "Refund of ₦4,500" })).toBeTruthy();
  });

  it("is there for a waybill too, which is still at the first step when it was paid", async () => {
    api.orders.refunds.mockResolvedValue([{ ...refund, amount_kobo: 80_000, text: "We could not collect it. ₦800 goes back to your card." }]);
    await show({ vertical: "waybill", waybill, status: "paid", payment: paid, progress: progress(0, "Drop it off at the hub"), actions: { ...nothing } });
    expect(await screen.findByText("We could not collect it. ₦800 goes back to your card.")).toBeTruthy();
  });
});

describe("something is sold out", () => {
  const asking = { ...cooking, changes: [question], actions: { ...nothing, cancel: true } };

  it("the question comes before everything else, and the page goes on asking the server", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true, now: new Date("2026-12-25T12:30:00Z") });
    await show(asking);
    const heading = await screen.findByRole("heading", { name: "Please choose" });
    expect(before(heading, screen.getByRole("heading", { level: 1 }))).toBe(true);
    expect(screen.getByText("The shop says: The mix is finished")).toBeTruthy();
    expect(screen.getByText("1:38 PM").parentElement!.textContent).toBe("Please choose until 1:38 PM · 8 minutes left");
    expect(api.orders.get).toHaveBeenCalledTimes(1);
    await act(() => vi.advanceTimersByTimeAsync(5_000));
    await waitFor(() => expect(api.orders.get).toHaveBeenCalledTimes(2));
  });

  it("stays first when the page can't be read again", async () => {
    const { lookAgain } = await show(asking);
    const heading = await screen.findByRole("heading", { name: "Please choose" });
    api.orders.get.mockRejectedValueOnce(offline);
    await lookAgain();
    expect(before(heading, await screen.findByText(offline.message))).toBe(true);
  });

  it("the answer goes to the server once; then the things, the total and the refund are what they are now", async () => {
    await show(asking);
    const text = "Chapman was sold out: it was taken off, and ₦5,268.75 is on its way back to you.";
    api.orders.answerChange.mockImplementation(async () => {
      api.orders.refunds.mockResolvedValue([refund]);
      return (order = { ...order, breakdown: { ...base.breakdown, total_kobo: 300_000 }, refund_total_kobo: 526_875, changes: [{ ...question, state: "removed", choices: [], text }] });
    });
    pressTwice(await screen.findByRole("button", { name: /Leave it out/ }));
    const lines = await screen.findByRole("list", { name: "Changes to your order" });
    expect(lines.textContent).toBe(text);
    expect(api.orders.answerChange.mock.calls).toEqual([["o1", "c1", "remove"]]);
    expect(screen.queryByRole("heading", { name: "Please choose" })).toBeNull();
    expect(screen.getByText("₦3,000")).toBeTruthy();
    expect(await screen.findByRole("heading", { name: "Refund of ₦5,268.75" })).toBeTruthy();
  });

  it("somebody else has decided it: the page says what became of it", async () => {
    await show(asking);
    const text = "Chapman was sold out: we took it off, because we had no answer.";
    api.orders.answerChange.mockImplementation(async () => {
      order = { ...order, changes: [{ ...question, state: "removed", choices: [], text }] };
      throw refused("already_decided", "This was decided already.");
    });
    fireEvent.click(await screen.findByRole("button", { name: /Leave it out/ }));
    expect((await screen.findAllByText(text)).length).toBe(2); // where the question was, and under the things
    expect(screen.queryByRole("heading", { name: "Please choose" })).toBeNull();
  });
});

describe("where the order is and when it arrives", () => {
  it("says when it arrives, and what was promised once it comes later", async () => {
    const { lookAgain } = await show(cooking);
    expect(await screen.findByRole("heading", { level: 1, name: "Preparing your food" })).toBeTruthy();
    expect(screen.getByText("2:20 PM")).toBeTruthy();
    expect(screen.queryByText(/was 2:05 PM/)).toBeNull();
    expect(within(screen.getByRole("list", { name: "Order progress" })).getByText("Preparing").closest("li")!.getAttribute("aria-current")).toBe("step");

    await lookAgain({ late: true });
    expect(await screen.findByText(/was 2:05 PM/)).toBeTruthy();
    expect(screen.queryByText(/In about/)).toBeNull(); // no rider has it yet
  });

  it("marks what has happened, as the headline says it, and never the step that is still to come", async () => {
    const steps = () => within(screen.getByRole("list", { name: "Order progress" })).getAllByRole("listitem").map((li) =>
      (li.getAttribute("aria-current") ? "> " : within(li).queryByRole("img", { name: "Done" }) ? "+ " : "") + li.textContent);
    const { lookAgain } = await show({ ...cooking, status: "submitted_to_restaurant", progress: progress(1, "Sent to restaurant") });
    await screen.findByRole("heading", { level: 1, name: "Sent to restaurant" });
    expect(steps()).toEqual(["> Order placed", "Accepted", "Preparing", "On the way", "Delivered"]);
    await lookAgain({ status: "ready_for_pickup", progress: progress(3, "Ready for pickup") });
    await screen.findByRole("heading", { level: 1, name: "Ready for pickup" });
    expect(steps()).toEqual(["+ Order placed", "+ Accepted", "+ Preparing", "On the way", "Delivered"]);
    await lookAgain({ status: "in_transit", progress: progress(3, "On the way to you") });
    await screen.findByRole("heading", { level: 1, name: "On the way to you" });
    expect(steps()).toEqual(["+ Order placed", "+ Accepted", "+ Preparing", "> On the way", "Delivered"]);
  });

  it("shows the rider who has it: what they do, the vehicle, live minutes and a number to call", async () => {
    await show(onTheWay);
    expect(await screen.findByText("Musa Test is on the way to you")).toBeTruthy();
    expect(within(screen.getByRole("list", { name: "Order progress" })).getByText("On the way").closest("li")!.getAttribute("aria-current")).toBe("step");
    expect(await screen.findByText("In about 12 min (live traffic)")).toBeTruthy();
    expect(screen.getByText("Motorcycle · +2348000000001 · updated 1:29 PM")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Call Musa Test" }).getAttribute("href")).toBe("tel:+2348000000001");
  });

  it("says nothing about minutes when there are none", async () => {
    api.orders.tracking.mockResolvedValueOnce({ ...position, eta_minutes: 0 });
    await show(onTheWay);
    expect(await screen.findByText(/updated 1:29 PM/)).toBeTruthy();
    expect(screen.queryByText(/In about/)).toBeNull();
    expect(screen.queryByText("0")).toBeNull();
  });

  it("follows the rider to the door, and lets them go once it is delivered", async () => {
    const { lookAgain } = await show({ ...onTheWay, status: "rider_assigned", progress: progress(2, "Preparing your food, rider on the way") });
    expect(await screen.findByText("Musa Test is on the way to Ofada Hub")).toBeTruthy();
    await lookAgain({ arrived_at_shop_at: "2026-12-25T12:40:00Z" });
    expect(await screen.findByText("Musa Test is at Ofada Hub")).toBeTruthy();
    await lookAgain({ status: "in_transit", arrived_at_door_at: "2026-12-25T13:10:00Z" });
    expect(await screen.findByText("Musa Test is outside")).toBeTruthy();
    expect(screen.queryByText("2:20 PM")).toBeNull();
    await lookAgain({ ...completed, rider: { name: "Musa Test", phone: null, vehicle: "motorcycle" } });
    expect(await screen.findByRole("heading", { level: 1, name: "Completed" })).toBeTruthy();
    expect(screen.queryByText(/Musa Test/)).toBeNull();
    expect(screen.queryByRole("link", { name: /Call/ })).toBeNull();
  });

  it("speaks of collecting an order that the customer picks up", async () => {
    await show({ ...cooking, fulfillment: "pickup" });
    expect((await screen.findByText("2:20 PM")).parentElement!.textContent).toBe("Ready about 2:20 PM");
    expect(screen.getByText("Collected")).toBeTruthy();
    expect(await screen.findByText("5678")).toBeTruthy();
    expect(screen.queryByText("Delivered")).toBeNull();
  });

  it("only says when it arrives once nobody knows the minutes any more", async () => {
    api.orders.tracking.mockResolvedValue({ ...position, eta_minutes: null, eta_source: null, rider_location: null });
    await show(onTheWay);
    expect(await screen.findByText(/updated 1:29 PM/)).toBeTruthy();
    expect(screen.getByText("2:20 PM").parentElement!.textContent).toBe("Arrives about 2:20 PM");
    expect(screen.queryByText(/In about|null/)).toBeNull();
  });
});

describe("collecting it", () => {
  const collect = { ...cooking, fulfillment: "pickup", restaurant_address: "10 Test Road, Yaba", restaurant_location: { lat: 6.51, lng: 3.37 } };

  it("says where the shop is, with the way there, and shows the pickup code", async () => {
    const { lookAgain } = await show(collect);
    expect(await screen.findByText("5678")).toBeTruthy();
    expect(screen.getByText(/^Pickup code:/)).toBeTruthy();
    expect(screen.getByText("Collect it at").parentElement!.textContent).toContain("Ofada Hub10 Test Road, Yaba");
    const map = new URL(screen.getByRole("link", { name: "Show it on the map" }).getAttribute("href")!);
    expect(map.hostname).toMatch(/google\.com$/);
    expect(map.search).toContain("6.51");
    expect(screen.queryByText("1234")).toBeNull();

    await lookAgain({ status: "completed", progress: progress(5, "Collected") });
    await waitFor(() => expect(screen.queryByText("Collect it at")).toBeNull());
  });

  it("already says where it is while it is not paid, and does without an address that is not there", async () => {
    await show({ actions: { ...nothing, pay: true }, fulfillment: "pickup", restaurant_address: "10 Test Road, Yaba", restaurant_location: null });
    expect(await screen.findByText("10 Test Road, Yaba")).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Show it on the map" })).toBeNull();
    cleanup();
    await show({ ...cooking, fulfillment: "pickup" });
    expect((await screen.findByText("Collect it at")).parentElement!.textContent).toBe("Collect it atOfada Hub");
  });

  it("a waybill never shows the hub where it was handed in as the place to collect, and has its history", async () => {
    api.orders.events.mockResolvedValue([{ id: "e1", at: "2026-12-25T12:01:00Z", kind: "step", text: "Handed in at Test Hub Lagos" }]);
    await show({
      ...collect, vertical: "waybill", waybill, status: "in_transit", restaurant_name: "Interstate", restaurant_address: "1 Hub Road, Lagos",
      progress: progress(3, "On the road"), estimated_delivery_at: null,
    });
    expect(await screen.findByText("Handed in at Test Hub Lagos")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "What happened" })).toBeTruthy();
    expect(screen.queryByText("Collect it at")).toBeNull();
    expect(document.body.textContent).not.toContain("1 Hub Road, Lagos");
  });
});

describe("the rider's photo", () => {
  const withPhoto = { ...completed, photo_at: "2026-12-25T13:19:00Z" };

  it("is only loaded when the customer asks for it, and let go again", async () => {
    const picture = new Blob(["test"], { type: "image/jpeg" });
    const make = vi.fn(() => "blob:test-1");
    const free = vi.fn();
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: make, revokeObjectURL: free }));
    api.orders.photo.mockRejectedValueOnce(offline).mockResolvedValue(picture);
    await show(withPhoto);
    expect(await screen.findByText("The rider took a photo")).toBeTruthy();
    expect(screen.getByText("2:19 PM")).toBeTruthy();
    expect(api.orders.photo).not.toHaveBeenCalled();

    fireEvent.click(button("Show the photo"));
    expect(await screen.findByText(offline.message)).toBeTruthy();
    fireEvent.click(button("Try again"));
    expect((await screen.findByRole("img", { name: "What the rider handed over" })).getAttribute("src")).toBe("blob:test-1");
    expect(api.orders.photo).toHaveBeenLastCalledWith("o1");
    expect(make).toHaveBeenCalledWith(picture);
    expect(free).not.toHaveBeenCalled();
    fireEvent.click(button("Hide the photo"));
    expect(screen.queryByRole("img", { name: "What the rider handed over" })).toBeNull();
    expect(free).toHaveBeenCalledWith("blob:test-1");
  });

  it("is not spoken of when there is none", async () => {
    await show(completed);
    await screen.findByRole("heading", { level: 1, name: "Completed" });
    expect(screen.queryByText("The rider took a photo")).toBeNull();
  });
});

describe("the request about this order", () => {
  const request = { id: "t2", reference: "HELP-7K3F2", order_id: "o1", status: "open", status_label: "We are looking into it", answer_text: "We answer within a day." };

  it("names the newest one of this order", async () => {
    api.support.mine.mockResolvedValue([{ ...request, id: "t3", order_id: "o9", reference: "HELP-OTHER" }, request, { ...request, id: "t1", reference: "HELP-OLDER" }]);
    await show(completed);
    const card = (await screen.findByText("Your request HELP-7K3F2")).parentElement!;
    expect(within(card).getByText("We are looking into it")).toBeTruthy();
    expect(within(card).getByText("We answer within a day.")).toBeTruthy();
    expect(within(card).getByRole("link", { name: "Open your request" }).getAttribute("href")).toBe("/support/t2");
    expect(screen.queryByText(/HELP-O/)).toBeNull();
    expect(api.support.mine).toHaveBeenCalledWith("customer");
  });

  it("also of an order that is not paid yet: somebody may have paid all the same", async () => {
    api.support.mine.mockResolvedValue([request]);
    await show({ actions: { ...nothing, pay: true, report_problem: false } });
    expect(await screen.findByText("Your request HELP-7K3F2")).toBeTruthy();
  });

  it("also the one that the server opens after \"I did not receive this order\"", async () => {
    await show({ ...completed, actions: { ...nothing, not_received: true } });
    fireEvent.click(await screen.findByRole("button", { name: "I did not receive this order" }));
    expect(screen.queryByText(/^Your request/)).toBeNull();
    api.orders.dispute.mockImplementation(async () => {
      api.support.mine.mockResolvedValue([{ ...request, category: "not_received" }]);
      return (order = { ...order, status: "disputed", progress: progress(-1, "Under review"), actions: nothing });
    });
    fireEvent.change(screen.getByLabelText("What happened?"), { target: { value: "Nobody came" } });
    fireEvent.click(button("Yes, it did not arrive"));
    expect(await screen.findByText("Your request HELP-7K3F2")).toBeTruthy();
  });
});

describe("the news about it", () => {
  it("is read by whoever has the page open: the bell keeps no dot for it", async () => {
    const news = (id: string, order_id: string, read_at: string | null = null) => ({ id, kind: "order", title: "On the way", body: "", data: { order_id }, created_at: "2026-12-25T12:20:00Z", read_at });
    api.me.notifications.mockResolvedValue([news("n1", "o1"), news("n2", "o2"), news("n3", "o1", "2026-12-25T12:21:00Z")]);
    const { lookAgain } = await show({ updated_at: "2026-12-25T12:20:00Z" });
    await waitFor(() => expect(api.me.readNotifications).toHaveBeenCalledWith(["n1"], "customer"));
    api.me.notifications.mockResolvedValue([news("n4", "o1"), news("n1", "o1", "2026-12-25T12:30:00Z")]);
    await lookAgain(); // nothing has happened
    expect(api.me.notifications).toHaveBeenCalledTimes(1);
    await lookAgain({ updated_at: "2026-12-25T12:31:00Z" });
    await waitFor(() => expect(api.me.readNotifications).toHaveBeenLastCalledWith(["n4"], "customer"));
  });
});

describe("waiting for a rider", () => {
  const noRider = {
    ...cooking, status: "restaurant_accepted", progress: progress(2, "Finding a rider"), actions: { ...nothing, cancel: true },
    cancel_note: "You get all your money back.",
    waiting: { kind: "rider", since: "2026-12-25T12:10:00Z", text: "We are still looking for a rider. You can keep waiting, or cancel and get all your money back." },
  };

  it("the customer can keep waiting, and can still cancel later", async () => {
    const { lookAgain } = await show(noRider);
    expect(await screen.findByText(noRider.waiting.text)).toBeTruthy();
    noButton("Cancel order"); // one way to cancel at a time
    fireEvent.click(button("Keep waiting"));
    expect(screen.queryByText(noRider.waiting.text)).toBeNull();
    expect(button("Cancel order")).toBeTruthy();
    expect(screen.getByText("You get all your money back.")).toBeTruthy();
    await lookAgain({ updated_at: "2026-12-25T12:31:00Z" });
    expect(screen.queryByText(noRider.waiting.text)).toBeNull();
    expect(api.orders.cancel).not.toHaveBeenCalled();
  });

  it("asks before it cancels, sends it once, and shows the answer", async () => {
    await show(noRider);
    const called = { ...base, ...noRider, status: "refund_pending", progress: progress(-1, "Refund in progress"), actions: nothing, waiting: null, cancel_note: null,
      cancellation: { by: "customer", text: "You cancelled this order." } };
    api.orders.cancel.mockResolvedValue(called);
    fireEvent.click(await screen.findByRole("button", { name: "Cancel and refund" }));
    expect(screen.getByText("Order #PAY123 will be cancelled, and ₦4,500 is paid back to you. This cannot be undone.")).toBeTruthy();
    expect(api.orders.cancel).not.toHaveBeenCalled();
    api.orders.get.mockRejectedValue(offline); // the server's answer counts, also when the next look at the order fails
    pressTwice(button("Yes, cancel it"));
    expect(await screen.findByText("You cancelled this order.")).toBeTruthy();
    expect(api.orders.cancel.mock.calls).toEqual([["o1", undefined]]); // no reason given: we don't make one up
    expect(screen.getByRole("heading", { level: 1, name: "Refund in progress" })).toBeTruthy();
  });

  it("says why it could not be cancelled, also when a rider took it at that moment and the buttons are gone", async () => {
    await show(noRider);
    api.orders.cancel.mockImplementation(async () => {
      order = { ...base, ...onTheWay, status: "rider_assigned", waiting: null };
      throw refused("invalid_transition", "This order can no longer be cancelled in the app; please contact support");
    });
    fireEvent.click(await screen.findByRole("button", { name: "Cancel and refund" }));
    fireEvent.click(button("Yes, cancel it"));
    expect(await screen.findByText("Musa Test is on the way to Ofada Hub")).toBeTruthy();
    expect(screen.getByText("This order can no longer be cancelled in the app; please contact support")).toBeTruthy();
    noButton("Cancel and refund");
    noButton("Cancel order");
  });

  it("only says so as long as cancelling is not offered", async () => {
    await show({ ...noRider, actions: nothing, cancel_note: null, waiting: { ...noRider.waiting, text: "We are still looking for a rider." } });
    expect(await screen.findByText("We are still looking for a rider.")).toBeTruthy();
    noButton("Keep waiting");
    noButton(/Cancel/);
  });
});

describe("cancelling", () => {
  it("shows what the server says about it, next to the button or in its place", async () => {
    const { lookAgain } = await show({ ...cooking, status: "submitted_to_restaurant", actions: { ...nothing, cancel: true }, cancel_note: "Free until the restaurant accepts." });
    expect(await screen.findByText("Free until the restaurant accepts.")).toBeTruthy();
    expect(button("Cancel order")).toBeTruthy();
    await lookAgain({ actions: nothing, cancel_note: "The restaurant has started on it. Write to us if something is wrong." });
    expect(await screen.findByText("The restaurant has started on it. Write to us if something is wrong.")).toBeTruthy();
    noButton("Cancel order");
  });

  it("says nothing about money that was never paid", async () => {
    await show({ actions: { ...nothing, pay: true, cancel: true } });
    fireEvent.click(await screen.findByRole("button", { name: "Cancel order" }));
    expect(screen.getByText("Order #PAY123 will be cancelled. This cannot be undone.")).toBeTruthy();
  });

  it("asks why, and sends only what the customer chose or wrote", async () => {
    await show({ ...cooking, status: "submitted_to_restaurant", actions: { ...nothing, cancel: true } });
    api.orders.cancel.mockRejectedValue(offline);
    fireEvent.click(await screen.findByRole("button", { name: "Cancel order" }));
    fireEvent.click(screen.getByRole("radio", { name: "It takes too long" }));
    fireEvent.click(button("Yes, cancel it"));
    expect(await screen.findByText(offline.message)).toBeTruthy();
    fireEvent.click(button("Cancel order"));
    fireEvent.click(screen.getByRole("radio", { name: "Something else" }));
    fireEvent.change(screen.getByLabelText("Why are you cancelling?"), { target: { value: " My guests are not coming " } });
    fireEvent.click(button("Yes, cancel it"));
    await waitFor(() => expect(api.orders.cancel.mock.calls).toEqual([["o1", "It takes too long"], ["o1", "My guests are not coming"]]));
  });

  it("says why an order was called off", async () => {
    await show({
      status: "refunded", payment: { ...paid, status: "refunded" }, progress: progress(-1, "Refunded"), actions: { ...nothing, reorder: true },
      cancellation: { by: "shop", text: "Ofada Hub could not take your order: the kitchen is closed." },
    });
    expect(await screen.findByText("Ofada Hub could not take your order: the kitchen is closed.")).toBeTruthy();
    expect(screen.queryByRole("list", { name: "Order progress" })).toBeNull();
  });
});

describe("what happened", () => {
  const events = [
    { id: "e1", at: "2026-12-25T12:01:00Z", kind: "step", text: "Payment confirmed" },
    { id: "e2", at: "2026-12-25T12:05:00Z", kind: "step", text: "Ofada Hub accepted your order" },
    { id: "e3", at: "2026-12-25T12:20:00Z", kind: "note", text: "Ofada Hub needs 10 more minutes" },
    { id: "e4", at: "2026-12-25T12:21:00Z" }, // from before there were texts
  ];
  const list = () => within(screen.getByRole("list", { name: "What happened, the newest first" })).getAllByRole("listitem").map((li) => li.textContent);

  it("lists it, the newest first, and reads it again when the order has changed", async () => {
    api.orders.events.mockResolvedValue(events);
    const { lookAgain } = await show(cooking);
    expect(await screen.findByText("Payment confirmed")).toBeTruthy();
    expect(list()).toEqual(["Ofada Hub needs 10 more minutes1:20 PM", "Ofada Hub accepted your order1:05 PM", "Payment confirmed1:01 PM"]);
    expect(screen.getByText("Ofada Hub needs 10 more minutes").className).not.toContain("font-semibold"); // a note, not a step
    expect(api.orders.events).toHaveBeenCalledTimes(1);

    api.orders.events.mockResolvedValue([...events, { id: "e5", at: "2026-12-25T12:28:00Z", kind: "step", text: "Your order is ready" }]);
    await lookAgain({ status: "ready_for_pickup", progress: progress(3, "Ready") });
    expect(await screen.findByText("Your order is ready")).toBeTruthy();
  });

  it("says so when there is nothing yet, or when it cannot be read", async () => {
    api.orders.events.mockRejectedValueOnce(new ApiError(500, "error", "Something went wrong on our side"));
    await show(cooking);
    expect(await screen.findByText("Something went wrong on our side")).toBeTruthy();
    fireEvent.click(button("Try again"));
    expect(await screen.findByText("There is nothing to show yet.")).toBeTruthy();
  });
});

describe("delivery instructions", () => {
  const editable = { ...cooking, delivery_address: address, actions: { ...nothing, edit_instructions: true } };
  const open = async () => {
    fireEvent.click(await screen.findByRole("button", { name: "Change the delivery instructions" }));
    return { text: screen.getByLabelText<HTMLTextAreaElement>("Delivery instructions"), phone: screen.getByLabelText<HTMLInputElement>("Phone number") };
  };

  it("sends only what was changed, and shows it at once", async () => {
    await show(editable);
    expect(await screen.findByText("Blue gate")).toBeTruthy();
    expect(screen.getByText("The rider calls +2348000000002")).toBeTruthy();
    api.orders.updateInstructions.mockImplementation(async (_id: string, change: object) => (order = { ...order, delivery_address: { ...address, ...change } }));

    const { text } = await open();
    fireEvent.change(text, { target: { value: "Second floor " } });
    pressTwice(button("Save"));
    expect(await screen.findByText("Second floor")).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByText("Saved")).toBeTruthy();
    expect(api.orders.updateInstructions.mock.calls).toEqual([["o1", { instructions: "Second floor" }]]);

    const again = await open();
    fireEvent.change(again.phone, { target: { value: "0800 000 0009" } });
    fireEvent.click(button("Save"));
    expect(await screen.findByText("The rider calls +2348000000009")).toBeTruthy();
    expect(api.orders.updateInstructions).toHaveBeenLastCalledWith("o1", { contact_phone: "+2348000000009" });
  });

  it("has the estate, the house and the gate, and can clear them", async () => {
    const there = { ...address, estate: "Friends Colony Estate", building: "Block C, flat 4", gate: "Gate 2" };
    await show({ ...editable, delivery_address: there });
    const card = (await screen.findByText("Block C, flat 4, Friends Colony Estate")).parentElement!;
    expect(within(card).getByText("Gate: Gate 2")).toBeTruthy();
    expect(within(card).getByText("Blue gate")).toBeTruthy();
    expect(screen.getByText("Delivering to Block C, flat 4, 1 Test Street, Friends Colony Estate, Yaba")).toBeTruthy(); // it is under way
    api.orders.updateInstructions.mockImplementation(async (_id: string, change: object) => (order = { ...order, delivery_address: { ...there, ...change } }));
    await open();
    fireEvent.change(screen.getByLabelText("House, block, floor or flat (optional)"), { target: { value: " Block D, flat 1 " } });
    fireEvent.change(screen.getByLabelText("Gate or entrance (optional)"), { target: { value: " " } });
    fireEvent.click(button("Save"));
    expect(await screen.findByText("Block D, flat 1, Friends Colony Estate")).toBeTruthy();
    expect(api.orders.updateInstructions.mock.calls).toEqual([["o1", { building: "Block D, flat 1", gate: "" }]]);
    expect(screen.queryByText(/^Gate:/)).toBeNull();
  });

  it("does not send a number that cannot be called, or nothing at all", async () => {
    await show(editable);
    const { phone } = await open();
    fireEvent.change(phone, { target: { value: "12345" } });
    fireEvent.click(button("Save"));
    expect(screen.getByText("Enter a Nigerian phone number, like 0803 000 0000 or +234 803 000 0000")).toBeTruthy();
    fireEvent.change(phone, { target: { value: "0800 000 0002" } }); // the same number, written differently
    fireEvent.click(button("Save"));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.orders.updateInstructions).not.toHaveBeenCalled();
  });

  it("keeps what is being typed when the page looks again, and says why the server refused it", async () => {
    const { lookAgain } = await show(editable);
    const { text } = await open();
    fireEvent.change(text, { target: { value: "Second floor" } });
    await lookAgain({ delivery_address: { ...address, instructions: "Changed in the app", contact_phone: "+2348000000007" } });
    expect(text.value).toBe("Second floor");

    api.orders.updateInstructions.mockImplementation(async () => {
      order = { ...order, status: "completed", actions: nothing };
      throw refused("conflict", "The delivery instructions of this order can no longer be changed");
    });
    fireEvent.click(button("Save"));
    expect(await screen.findByText("The delivery instructions of this order can no longer be changed")).toBeTruthy();
    expect(api.orders.updateInstructions).toHaveBeenCalledWith("o1", { instructions: "Second floor" }); // not the old number
    await waitFor(() => noButton("Change the delivery instructions"));
    fireEvent.click(screen.getAllByRole("button", { name: "Close" }).at(-1)!);
    expect(screen.getByText("The delivery instructions of this order can no longer be changed")).toBeTruthy(); // it was not saved
  });
});

describe("what is in it", () => {
  const card = async () => (await screen.findByRole("heading", { level: 2, name: "Ofada Hub" })).parentElement!;

  it("shows what the kitchen was told, and what happens when something is sold out", async () => {
    const [line] = base.lines;
    const { lookAgain } = await show({
      ...cooking, if_unavailable: "remove", lines: [{ ...line, notes: "No onions. Allergies: groundnuts" }, { ...line, item_id: "chapman", name: "Chapman" }],
    });
    const things = within(await card()).getAllByRole("listitem").map((li) => li.textContent);
    expect(things).toEqual(["1 × Ofada rice“No onions. Allergies: groundnuts”₦3,500", "1 × Chapman₦3,500"]);
    expect(screen.getByText("If something is sold out: Take it off and refund me")).toBeTruthy();
    await lookAgain(completed);
    await waitFor(() => expect(screen.queryByText(/^If something is sold out/)).toBeNull()); // that is over
    expect(screen.getByText("“No onions. Allergies: groundnuts”")).toBeTruthy();
  });

  it("shows what makes up the total, and what went back", async () => {
    await show({ ...cooking, breakdown: { ...base.breakdown, vat_kobo: 7_500, discount_kobo: 57_500, total_kobo: 400_000 }, refund_total_kobo: 100_000 });
    const rows = [...(await card()).querySelectorAll("dl > div")].map((row) => row.textContent);
    expect(rows).toEqual(expect.arrayContaining(["Products₦3,500", "Delivery₦800", "Service fee₦200", "VAT on fees₦75", "Discount-₦575"]));
    expect(screen.getByText("Total").parentElement!.textContent).toBe("Total₦4,000");
    expect(screen.getByText("Refunded").parentElement!.textContent).toBe("Refunded₦1,000");
  });

  it("speaks of delivering only while it is under way", async () => {
    const { lookAgain } = await show({ ...onTheWay, delivery_address: address });
    expect(await screen.findByText("Delivering to 1 Test Street, Yaba")).toBeTruthy();
    await lookAgain({ ...completed, rider: null });
    expect(await screen.findByText("Delivered to 1 Test Street, Yaba")).toBeTruthy();
    await lookAgain({ status: "refunded", progress: progress(-1, "Refunded") });
    expect(await screen.findByText("Address: 1 Test Street, Yaba")).toBeTruthy();
    expect(screen.queryByText(/^Deliver(ing|ed) to/)).toBeNull();
  });

  it("says for when an order for later is, also before it is paid", async () => {
    await show({ actions: { ...nothing, pay: true }, scheduled_for: "2026-12-31T12:00:00Z", estimated_delivery_at: "2026-12-31T12:00:00Z" });
    expect((await screen.findByText(/^For/)).textContent).toMatch(/^For Thu 31 Dec,? 1:00 PM$/);
  });
});

describe("I did not receive this order", () => {
  const arrived = { ...completed, actions: { ...nothing, not_received: true }, dispute_until: "2026-12-27T13:20:00Z" };

  it("wants a clear yes and a reason, and is sent once", async () => {
    await show(arrived);
    fireEvent.click(await screen.findByRole("button", { name: "I did not receive this order" }));
    expect(screen.getByText(/^You can tell us until 27 Dec,? 2:20 PM$/)).toBeTruthy();
    fireEvent.click(button("Yes, it did not arrive"));
    expect(screen.getByText("Tell us in a few words what happened")).toBeTruthy();
    expect(api.orders.dispute).not.toHaveBeenCalled();

    api.orders.dispute.mockImplementation(async () => (order = { ...order, status: "disputed", progress: progress(-1, "Under review"), actions: nothing }));
    fireEvent.change(screen.getByLabelText("What happened?"), { target: { value: " Nobody came " } });
    pressTwice(button("Yes, it did not arrive"));
    expect(await screen.findByRole("heading", { level: 1, name: "Under review" })).toBeTruthy();
    expect(api.orders.dispute.mock.calls).toEqual([["o1", "Nobody came"]]);
    expect(screen.queryByRole("dialog")).toBeNull();
    noButton("I did not receive this order");
  });

  it("can be left without telling anybody, and says why it was refused", async () => {
    await show(arrived);
    fireEvent.click(await screen.findByRole("button", { name: "I did not receive this order" }));
    fireEvent.click(button("Go back"));
    expect(screen.queryByRole("dialog")).toBeNull();

    api.orders.dispute.mockImplementation(async () => {
      order = { ...order, actions: nothing };
      throw refused("conflict", "Disputes must be raised within 48 hours of delivery");
    });
    fireEvent.click(button("I did not receive this order"));
    fireEvent.change(screen.getByLabelText("What happened?"), { target: { value: "Nobody came" } });
    fireEvent.click(button("Yes, it did not arrive"));
    expect(await screen.findByText("Disputes must be raised within 48 hours of delivery")).toBeTruthy();
    await waitFor(() => noButton("I did not receive this order"));
    expect(screen.getByText("Disputes must be raised within 48 hours of delivery")).toBeTruthy();
  });
});

describe("after the order", () => {
  it("a guest is not asked to sign in, neither while it is on its way nor once they have it (ADR-0032)", async () => {
    const asks = () => screen.queryAllByText(/sign in|save your account|continue with/i);
    const { lookAgain } = await show(onTheWay);
    await screen.findByRole("heading", { level: 1, name: "On the way to you" });
    expect(asks()).toEqual([]);
    await lookAgain(completed);
    await screen.findByRole("heading", { level: 1, name: "Completed" });
    expect(asks()).toEqual([]);
  });

  /** Chooses these stars in the row for the shop, the delivery or, when there is only one, the "Rating". */
  const give = async (what: string, stars: string) =>
    fireEvent.click(within(await screen.findByRole("radiogroup", { name: what })).getByRole("radio", { name: stars }));

  it("can be reviewed once: the shop and the delivery each get their own stars", async () => {
    await show({ ...completed, actions: { ...nothing, review: true } });
    await screen.findByRole("heading", { name: "How was it?" });
    expect(screen.getAllByRole("radio", { checked: false })).toHaveLength(10); // nobody has chosen for them
    noButton("Submit review");
    await give("The delivery", "1 star");
    fireEvent.click(button("Submit review"));
    expect(screen.getByRole("alert").textContent).toBe("Choose stars for Ofada Hub too");
    expect(api.orders.review).not.toHaveBeenCalled();
    await give("Ofada Hub", "4 stars");
    expect(screen.queryByRole("alert")).toBeNull();
    api.orders.review.mockRejectedValueOnce(refused("conflict", "You have already reviewed this order"));
    fireEvent.click(button("Submit review"));
    expect(await screen.findByText("You have already reviewed this order")).toBeTruthy();

    api.orders.review.mockResolvedValue({});
    pressTwice(button("Submit review"));
    expect(await screen.findByText("Thank you for your review.")).toBeTruthy();
    expect(api.orders.review).toHaveBeenCalledTimes(2);
    expect(api.orders.review).toHaveBeenLastCalledWith("o1", { food_rating: 4, delivery_rating: 1, comment: undefined });
  });

  it.each([
    ["the delivery can be left out", {}, "Ofada Hub", undefined],
    ["an order they collected has only a shop", { fulfillment: "pickup" }, "Rating", undefined],
    ["a package has only a delivery", { vertical: "parcel", restaurant_name: "Yummy Chops Packages", lines: [], parcel }, "Rating", 5],
  ])("stars: %s", async (_, more, what, delivery) => {
    await show({ ...completed, ...more, actions: { ...nothing, review: true } });
    api.orders.review.mockResolvedValue({});
    await give(what, "5 stars");
    fireEvent.click(button("Submit review"));
    expect(await screen.findByText("Thank you for your review.")).toBeTruthy();
    expect(api.orders.review.mock.calls).toEqual([["o1", { food_rating: 5, delivery_rating: delivery, comment: undefined }]]);
  });

  it("can be ordered again: what the shop still sells goes into the cart, at today's prices", async () => {
    await show({ ...completed, actions: { ...nothing, reorder: true } });
    api.orders.reorderLines.mockResolvedValue(stillSold);
    pressTwice(await screen.findByRole("button", { name: "Order again" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/cart"));
    expect(api.orders.reorderLines.mock.calls).toEqual([["o1"]]);
    expect(inCart()).toEqual([expect.objectContaining({ restaurant_id: "r1", item_id: "ofada", name: "Ofada rice", quantity: 2, unit_price_kobo: 360_000 })]);
  });

  it("a problem is reported on its own page, with the order chosen", async () => {
    await show(completed);
    expect((await screen.findByRole("link", { name: "Report a problem" })).getAttribute("href")).toBe("/support/new?order=o1");
    expect(screen.queryByRole("link", { name: /Need help/ })).toBeNull();
    expect(screen.getByRole("link", { name: "Print my receipt" }).getAttribute("href")).toBe("/orders/o1/receipt");
  });
});

describe("when something is missing", () => {
  it("without a connection the page keeps what it knew, says so, and goes on by itself", async () => {
    const { lookAgain } = await show(onTheWay);
    expect(await screen.findByText("In about 12 min (live traffic)")).toBeTruthy();
    api.orders.get.mockRejectedValueOnce(offline);
    await lookAgain();
    expect(await screen.findByText(offline.message)).toBeTruthy();
    expect(screen.getByText("What you see here is from 1:30 PM.")).toBeTruthy();
    expect(screen.getByRole("heading", { level: 1, name: "On the way to you" })).toBeTruthy();
    expect(screen.getByText("2:20 PM")).toBeTruthy();
    expect(screen.queryByText(/In about/)).toBeNull(); // nobody knows the minutes now
    expect(screen.getByRole("link", { name: "Call Musa Test" })).toBeTruthy();

    fireEvent.click(button("Try again"));
    await waitFor(() => expect(screen.queryByText(offline.message)).toBeNull());
    expect(screen.getByText("In about 12 min (live traffic)")).toBeTruthy();
  });

  it("what is pressed without a connection fails at once, instead of being sent some time later", async () => {
    await show({ ...cooking, status: "submitted_to_restaurant", actions: { ...nothing, cancel: true } });
    api.orders.cancel.mockRejectedValue(offline);
    onlineManager.setOnline(false); // as when the browser says so
    try {
      fireEvent.click(await screen.findByRole("button", { name: "Cancel order" }));
      fireEvent.click(button("Yes, cancel it"));
      expect(await screen.findByText(offline.message)).toBeTruthy();
      expect(button("Cancel order").hasAttribute("disabled")).toBe(false);
    } finally {
      onlineManager.setOnline(true);
    }
  });

  it("says so when the order could not be read at all", async () => {
    api.orders.get.mockRejectedValueOnce(offline);
    await show(cooking);
    expect(await screen.findByText(offline.message)).toBeTruthy();
    fireEvent.click(button("Try again"));
    expect(await screen.findByRole("heading", { level: 1, name: "Preparing your food" })).toBeTruthy();
  });

  it("an order of another account is not there, and trying again brings the same: the page leads on", async () => {
    api.orders.get.mockRejectedValue(new ApiError(404, "not_found", "Order not found"));
    await show({});
    expect((await screen.findByRole("alert")).textContent).toBe(
      "We can't find this orderIt may have been placed with another account. You can switch accounts under Profile.");
    noButton("Try again");
    expect(screen.getByRole("link", { name: "Orders" }).getAttribute("href")).toBe("/orders");
    expect(screen.getByRole("link", { name: "Profile" }).getAttribute("href")).toBe("/account");
    expect(document.body.textContent).not.toMatch(/sign in|log in/i); // ADR-0032
  });

  it("an answer without the new fields shows the order, and no button that the server did not allow", async () => {
    await show({ status: "rider_assigned", payment: paid, progress: progress(3, "Rider on the way to restaurant"), rider_name: "Musa", delivery_address: address });
    expect(await screen.findByText("Musa is on the way to Ofada Hub")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Need help with this order?" }).getAttribute("href")).toBe("/support/new?order=o1");
    expect(screen.queryAllByRole("button")).toHaveLength(0);
    expect(screen.queryByRole("link", { name: /Call|Report/ })).toBeNull();
  });
});

describe("a package", () => {
  const booked = { vertical: "parcel", parcel, restaurant_name: "Package delivery", payment: paid, delivery_address: address, estimated_delivery_at: "2026-12-25T13:20:00Z" };

  it("has words for packages, not for restaurants", async () => {
    const { lookAgain } = await show({
      ...booked, status: "ready_for_pickup", progress: progress(1, "Finding a rider"), actions: { ...nothing, cancel: true, edit_instructions: true },
      cancel_note: "Free until a rider takes your package.",
    });
    expect(await screen.findByText(/^Booking #PAY123/)).toBeTruthy();
    expect(screen.getByRole("heading", { level: 2, name: "Package to Ngozi Test" })).toBeTruthy();
    expect(screen.getByText("Heading to pickup")).toBeTruthy();
    fireEvent.click(button("Cancel booking"));
    expect(screen.getByText("Booking #PAY123 will be cancelled, and ₦4,500 is paid back to you. This cannot be undone.")).toBeTruthy();
    fireEvent.click(button("Keep my booking"));
    fireEvent.click(button("Change the delivery instructions"));
    expect(screen.getByLabelText("Recipient's phone number")).toBeTruthy();
    expect(screen.queryByLabelText(/Estate|House|Gate or entrance/)).toBeNull(); // the drop-off of a package has none of them
    fireEvent.click(screen.getAllByRole("button", { name: "Close" }).at(-1)!);

    await lookAgain({ status: "rider_assigned", progress: progress(2, "Rider heading to pickup"), actions: nothing, rider: onTheWay.rider });
    expect(await screen.findByText("Musa Test is on the way to the pickup")).toBeTruthy();
    await lookAgain({ status: "picked_up", progress: progress(3, "Package picked up") });
    expect(await screen.findByText("Musa Test is on the way to Ngozi Test")).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/restaurant|kitchen|food|dish/i);
  });

  it("that was booked for later says when it is collected, until the rider has it", async () => {
    const { lookAgain } = await show({
      ...booked, status: "paid", progress: progress(1, "Booking confirmed"), actions: { ...nothing, cancel: true },
      scheduled_for: "2026-12-28T09:00:00Z", estimated_delivery_at: "2026-12-28T10:15:00Z",
    });
    const pickup = () => screen.queryByText(/^Pickup:/);
    expect((await screen.findByText(/^Pickup:/)).textContent).toMatch(/^Pickup: Mon 28 Dec,? 10:00 AM$/);
    expect(screen.getByText(/^28 Dec,? 11:15 AM$/).parentElement!.textContent).toMatch(/^Arrives about/);
    await lookAgain({ status: "rider_assigned", progress: progress(2, "Rider heading to pickup"), rider: onTheWay.rider });
    expect(pickup()).toBeTruthy();
    await lookAgain({ status: "picked_up", progress: progress(3, "Package picked up") });
    await waitFor(() => expect(pickup()).toBeNull());
  });

  it("asks the sender to check with the recipient first", async () => {
    await show({ ...booked, status: "completed", progress: progress(5, "Delivered"), actions: { ...nothing, not_received: true, review: true } });
    fireEvent.click(await screen.findByRole("button", { name: "My package did not arrive" }));
    expect(screen.getByText(/Please ask the recipient and the people around them first/)).toBeTruthy();
    fireEvent.click(screen.getByRole("radio", { name: "5 stars" }));
    expect(screen.getByPlaceholderText("Tell us how it went (optional)")).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/restaurant|kitchen|food|dish/i);
  });
});
