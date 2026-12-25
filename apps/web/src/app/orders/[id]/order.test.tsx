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
const parcel = {
  size: "small", category: "documents", description: "Papers",
  pickup: { name: "Ada Test", phone: "+2348000000003", line1: "2 Test Street", area: "Ikeja" },
  dropoff: { name: "Ngozi Test", phone: "+2348000000002", line1: "1 Test Street", area: "Yaba" },
};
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
    cancel: vi.fn(), updateInstructions: vi.fn(), dispute: vi.fn(), review: vi.fn(), reorder: vi.fn(),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));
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

  it("says what was refunded", async () => {
    await show({ status: "refunded", payment: { ...paid, status: "refunded" }, refund_total_kobo: 450_000, progress: progress(-1, "Refunded") });
    expect((await screen.findAllByText(/^Refunded/)).some((e) => e.textContent === "Refunded ₦4,500")).toBe(true);
    expect(document.body.textContent).not.toMatch(/wallet/i);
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
    expect(api.orders.cancel).not.toHaveBeenCalled();
    api.orders.get.mockRejectedValue(offline); // the server's answer counts, also when the next look at the order fails
    pressTwice(button("Yes, cancel it"));
    expect(await screen.findByText("You cancelled this order.")).toBeTruthy();
    expect(api.orders.cancel).toHaveBeenCalledTimes(1);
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
  it("can be reviewed once", async () => {
    await show({ ...completed, actions: { ...nothing, review: true } });
    fireEvent.click(await screen.findByRole("radio", { name: "4 stars" }));
    api.orders.review.mockRejectedValueOnce(refused("conflict", "You have already reviewed this order"));
    fireEvent.click(button("Submit review"));
    expect(await screen.findByText("You have already reviewed this order")).toBeTruthy();

    api.orders.review.mockResolvedValue({});
    pressTwice(button("Submit review"));
    expect(await screen.findByText("Thank you for your review.")).toBeTruthy();
    expect(api.orders.review).toHaveBeenCalledTimes(2);
    expect(api.orders.review).toHaveBeenLastCalledWith("o1", { food_rating: 4, delivery_rating: 4, comment: undefined });
  });

  it("can be ordered again: everything goes into the cart, at the prices the server gives", async () => {
    await show({ ...completed, actions: { ...nothing, reorder: true } });
    const again = await screen.findByRole("button", { name: "Order again" });
    api.orders.reorder.mockRejectedValueOnce(refused("restaurant_unavailable", "Ofada Hub is not taking orders right now."));
    fireEvent.click(again);
    expect(await screen.findByText("Ofada Hub is not taking orders right now.")).toBeTruthy();
    expect(push).not.toHaveBeenCalled();

    api.orders.reorder.mockResolvedValue({
      id: "q1", restaurant_id: "r1", restaurant_name: "Ofada Hub",
      lines: [{
        item_id: "ofada", name: "Ofada rice", kind: "dish", quantity: 2, unit_price_kobo: 360_000, options_unit_price_kobo: 50_000, line_total_kobo: 820_000,
        selections: [{ group_id: "g", choice_ids: ["beef"] }], selection_labels: ["Beef"], notes: "Allergies: peanuts · less pepper",
      }],
    });
    pressTwice(button("Order again"));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/cart"));
    expect(button("Order again").hasAttribute("disabled")).toBe(true); // busy until the cart is open
    expect(api.orders.reorder).toHaveBeenCalledTimes(2);
    const saved = JSON.parse(window.localStorage.getItem(STORAGE_KEY)!) as { items: object[] };
    expect(saved.items).toEqual([expect.objectContaining({
      restaurant_id: "r1", restaurant_name: "Ofada Hub", item_id: "ofada", quantity: 2, unit_price_kobo: 410_000,
      selections: [{ group_id: "g", choice_ids: ["beef"] }], selection_labels: ["Beef"], notes: "Allergies: peanuts · less pepper",
    })]);
  });

  it("says what the shop no longer sells, and puts the rest into the cart", async () => {
    await show({ ...completed, actions: { ...nothing, reorder: true } });
    api.orders.reorder.mockResolvedValue({
      id: "q1", restaurant_id: "r1", restaurant_name: "Ofada Hub", missing: ["Chapman", "Chapman", "Puff puff"],
      lines: [{
        item_id: "ofada", name: "Ofada rice", kind: "dish", quantity: 1, unit_price_kobo: 360_000, options_unit_price_kobo: 0, line_total_kobo: 360_000,
        selections: [], selection_labels: [], notes: null,
      }],
    });
    fireEvent.click(await screen.findByRole("button", { name: "Order again" }));
    expect((await screen.findByText(/Not sold any more/)).textContent).toBe("Not sold any more: Chapman, Puff puff.");
    expect(screen.getByRole("link", { name: "Open your cart" }).getAttribute("href")).toBe("/cart");
    expect(push).not.toHaveBeenCalled(); // the customer opens the cart after reading it
    noButton("Order again"); // it would all go into the cart a second time
    const saved = JSON.parse(window.localStorage.getItem(STORAGE_KEY)!) as { items: { item_id: string }[] };
    expect(saved.items.map((i) => i.item_id)).toEqual(["ofada"]);
  });

  it("a problem is reported on the support page, with the order chosen", async () => {
    await show(completed);
    expect((await screen.findByRole("link", { name: "Report a problem" })).getAttribute("href")).toBe("/support?order=o1");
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

  it("an answer without the new fields shows the order, and no button that the server did not allow", async () => {
    await show({ status: "rider_assigned", payment: paid, progress: progress(3, "Rider on the way to restaurant"), rider_name: "Musa", delivery_address: address });
    expect(await screen.findByText("Musa is on the way to Ofada Hub")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Need help with this order?" }).getAttribute("href")).toBe("/support?order=o1");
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
    expect(screen.getByText("Booking #PAY123 will be cancelled. This cannot be undone.")).toBeTruthy();
    fireEvent.click(button("Keep my booking"));
    fireEvent.click(button("Change the delivery instructions"));
    expect(screen.getByLabelText("Recipient's phone number")).toBeTruthy();
    fireEvent.click(screen.getAllByRole("button", { name: "Close" }).at(-1)!);

    await lookAgain({ status: "rider_assigned", progress: progress(2, "Rider heading to pickup"), actions: nothing, rider: onTheWay.rider });
    expect(await screen.findByText("Musa Test is on the way to the pickup")).toBeTruthy();
    await lookAgain({ status: "picked_up", progress: progress(3, "Package picked up") });
    expect(await screen.findByText("Musa Test is on the way to Ngozi Test")).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/restaurant|kitchen|food|dish/i);
  });

  it("asks the sender to check with the recipient first", async () => {
    await show({ ...booked, status: "completed", progress: progress(5, "Delivered"), actions: { ...nothing, not_received: true, review: true } });
    fireEvent.click(await screen.findByRole("button", { name: "My package did not arrive" }));
    expect(screen.getByText(/Please ask the recipient and the people around them first/)).toBeTruthy();
    expect(screen.getByPlaceholderText("Tell us how it went (optional)")).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/restaurant|kitchen|food|dish/i);
  });
});
