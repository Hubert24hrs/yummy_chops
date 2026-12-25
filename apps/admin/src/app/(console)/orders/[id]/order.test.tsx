import { ApiError, type OrderMove } from "@gudmeal/api-client";
import { onlineManager, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

const today = new Date().toLocaleDateString("en-CA", { timeZone: "Africa/Lagos" });
/** A time of today in Lagos. */
const at = (time: string) => new Date(`${today}T${time}:00+01:00`).toISOString();
const event = (id: string, from: string | null, to: string, actor: string, time: string, metadata: object = {}, reason: string | null = null) =>
  ({ id, order_id: "o1", from_status: from, to_status: to, actor_type: actor, actor_id: actor === "system" ? "dispatch" : `${actor}-1`, reason, at: at(time), metadata });
const move = (to: string, label: string, more: object = {}) => ({ to, label, needs_refund_amount: false, needs_confirmation: false, ...more }) as OrderMove;
const offer = (n: number, over: object) => ({
  id: `o1-${n}`, rider_id: `u${n}`, rider_name: `Rider ${n}`, status: "declined", offered_at: at("14:05"), responded_at: at("14:06"), accepted_at: null,
  distance_km: 1.24, reason: null, by: null, ...over,
});
const ORDER = {
  id: "o1", short_code: "AP3YAH", vertical: "food", status: "rider_assigned", fulfillment: "delivery", channel: "web", restaurant_name: "Jollof Junction",
  customer_id: "c1", customer_name: "Ada Obi", customer_phone: "+2348011111111", rider_id: "u1", rider_name: "Chidi Okafor", rider_phone: "+2348000000200",
  rider_vehicle: "motorcycle", rider_changes: 1, search_since: at("14:03"), dispatch_attempts: 0, breakdown: { total_kobo: 770_938 }, refund_total_kobo: 0,
  lines: [{ item_id: "i1", name: "Dodo", quantity: 1, line_total_kobo: 150_000 }], allergy_notes: ["peanuts"], delivery_address: null, scheduled_for: null, settlement: null,
  created_at: at("14:00"), submitted_at: at("14:01"), accepted_at: at("14:02"), prep_minutes: 35, prep_promised_minutes: 20, ready_by: at("14:37"),
  rider_assigned_at: at("14:07"), promised_delivery_at: at("14:37"), told_delivery_at: at("14:46"), estimated_delivery_at: at("14:47"),
  ready_at: null, picked_up_at: null, delivered_at: null, completed_at: null, late: true, cancellation: null, parcel: null, waybill: null, trip_id: null,
};
const ANSWER = {
  order: ORDER as object,
  events: [
    event("e1", "submitted_to_restaurant", "restaurant_accepted", "restaurant", "14:02", { prep_minutes: 20 }),
    event("e2", "rider_assigned", "preparing", "staff", "14:04", { unassigned_rider: "u9", rider_name: "Musa Bello", by: "staff" }, "His bike broke down"),
    event("e3", "preparing", "rider_assigned", "staff", "14:07", { rider_name: "Chidi Okafor", manual: true }),
    event("e4", "rider_assigned", "rider_assigned", "restaurant", "14:10", { note: "more_time", minutes: 15 }),
    event("e5", "rider_assigned", "rider_assigned", "system", "14:11", { note: "late_told", arrives_at: at("14:46") }),
    event("e6", "rider_assigned", "rider_assigned", "rider", "14:20", { note: "arrived_at_shop", rider_name: "Chidi Okafor", noticed: true }),
    event("e7", "rider_assigned", "rider_assigned", "rider", "14:25", { note: "problem_reported", kind: "shop_not_ready" }),
    event("e8", "rider_assigned", "rider_assigned", "system", "14:26", { note: "something_new" }),
    { ...event("e9", "rider_assigned", "rider_assigned", "restaurant", "14:27", { note: "sold_out" }), kind: "note", text: "Dodo is sold out. You get ₦1,500 back" },
    { ...event("e10", "rider_assigned", "rider_assigned", "system", "14:28", { note: "charged_back" }), kind: "note", text: null }, // not for the customer
  ],
  moves: [move("picked_up", "The rider has collected it"), move("refund_pending", "Cancel and refund the customer")],
  rider_actions: { choose: true, take_off: true },
  offers: [
    offer(1, { status: "accepted", rider_name: "Chidi Okafor" }), offer(2, { reason: "Too far" }), offer(3, { status: "cancelled", by: "watch", distance_km: 0 }),
    offer(4, { status: "expired", distance_km: null }), // nobody knew where they were
  ],
  alerts: [{
    id: "a1", rule: "prep_late", title: "An order is not ready in time", text: "Jollof Junction should have it ready by now.", priority: "high", status: "open", minutes: 11,
    created_at: at("14:47"), order_id: "o1", order_code: "AP3YAH", shop: null, rider: null, assigned_name: null, resolution: null, notes: [],
  }],
  notices: [
    { id: "n1", title: "It takes longer", body: "It should now arrive at about 2:46 PM", created_at: at("14:11"), queued_at: at("14:11"), read_at: null },
    { id: "n2", title: "Order accepted", body: "It should arrive at about 2:37 PM", created_at: at("14:02"), queued_at: at("14:02"), read_at: at("14:03") },
  ],
};
type Answer = Partial<Omit<typeof ANSWER, "order">> & { order: object; ledger?: object[] };
const rider = (uid: string, name: string, over: object = {}) => ({ uid, name, vehicle: "motorcycle", status: "active", is_online: true, active_order_ids: [], ...over });
const RIDERS = [
  rider("u1", "Chidi Okafor"), rider("u2", "Tunde Ade", { is_online: false }), rider("u3", "Musa Bello", { active_order_ids: ["o9"] }),
  rider("u4", "Emeka Eze"), rider("u5", "Suspended Sam", { status: "suspended" }),
];
let answer: Answer = ANSWER;
let permissions: string[] = [];
const OPERATIONS = ["orders:read_all", "orders:intervene", "dispatch:manual", "riders:manage", "support:manage"];
const api = {
  me: { get: vi.fn(async () => ({ permissions })) },
  admin: {
    order: vi.fn(async (_id: string) => answer),
    riders: vi.fn(async () => RIDERS),
    transition: vi.fn(async (_id: string, _body: object) => ({})),
    assignRider: vi.fn(async (_id: string, _uid: string, _reason?: string, _override?: boolean) => ({})),
    unassignRider: vi.fn(async (_id: string, _reason: string) => ({})),
    openIncident: vi.fn(async (_body: object) => ({})),
    updateAlert: vi.fn(async (_id: string, _body: object) => ({})),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: ReactNode }) => <a href={href}>{children}</a> }));

const { default: OrderDetail } = await import("./page");
const params = Object.assign(Promise.resolve({ id: "o1" }), { status: "fulfilled", value: { id: "o1" } });
async function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(<QueryClientProvider client={qc}><Suspense><OrderDetail params={params} /></Suspense></QueryClientProvider>);
  await screen.findByRole("heading", { name: "Order #AP3YAH" });
  await waitFor(() => expect(api.me.get).toHaveBeenCalled());
  return () => act(() => qc.refetchQueries({ queryKey: ["admin-order"] }));
}
const press = (name: string) => screen.getByRole<HTMLButtonElement>("button", { name });
const fill = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const options = (label: string) => within(screen.getByLabelText(label)).getAllByRole("option").map((o) => o.textContent);

beforeEach(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
  answer = ANSWER;
  permissions = OPERATIONS;
});
afterEach(() => { cleanup(); onlineManager.setOnline(true); vi.clearAllMocks(); });

describe("the team's page of an order", () => {
  it("tells what happened, in words", async () => {
    await show();
    const steps = within(screen.getByRole("heading", { name: "Timeline" }).parentElement!).getAllByRole("listitem").map((li) => li.textContent);
    expect(steps).toEqual([
      expect.stringMatching(/2:02 PMAcceptedby the shop \(restaurant\)ready in 20 minutes$/),
      expect.stringMatching(/2:04 PMPreparingby our team \(staff-1\)Musa Bello was taken off“His bike broke down”$/),
      expect.stringMatching(/2:07 PMRider assignedby our team \(staff-1\)Chidi Okafor, chosen by our team$/),
      expect.stringMatching(/2:10 PMThe shop needs 15 more minutesby the shop \(restaurant\)$/),
      expect.stringMatching(/2:11 PMThe customer was told that it arrives at about 2:46 PMby the system$/),
      expect.stringMatching(/2:20 PMChidi Okafor is at the pickup \(seen by their position\)by the rider \(rider-1\)$/),
      expect.stringMatching(/2:25 PMThe rider reported a problem: the shop is not readyby the rider \(rider-1\)$/),
      expect.stringMatching(/2:26 PMsomething newby the system$/),
      // What this page has no words for is told as the customer reads it, if they do.
      expect.stringMatching(/2:27 PMDodo is sold out. You get ₦1,500 backby the shop \(restaurant\)$/),
      expect.stringMatching(/2:28 PMcharged backby the system$/),
    ]);
  });

  it("shows the times, the people to call, who was asked, the alerts and what the customer was told", async () => {
    await show();
    expect(screen.getByText("Late")).toBeTruthy();
    expect(screen.getByText("Allergies: peanuts")).toBeTruthy();
    const time = (what: string) => screen.getByText(what).nextElementSibling!.textContent;
    expect(["Placed", "Should be ready", "Promised for", "The customer was told", "We expect it"].map(time)).toEqual([
      "2:00 PM", "2:37 PM35 minutes, first it was 20", "2:37 PM", "2:46 PM", "2:47 PM",
    ]);
    expect(screen.queryByText("Collected")).toBeNull(); // not yet
    expect(screen.getByRole("link", { name: "Call the customer: +2348011111111" }).getAttribute("href")).toBe("tel:+2348011111111");
    expect(screen.getByRole("link", { name: "+2348000000200" }).getAttribute("href")).toBe("tel:+2348000000200");
    expect(screen.getByText("1 rider had it before and did not collect it.")).toBeTruthy();

    const asked = within(screen.getByRole("heading", { name: "Riders who were asked" }).parentElement!).getAllByRole("listitem").map((li) => li.textContent);
    expect(asked).toEqual([
      "2:05 PMChidi OkaforTook it1.2 km from the pickup",
      "2:05 PMRider 2Said no1.2 km from the pickup“Too far”",
      "2:05 PMRider 3Taken off: they did not come",
      "2:05 PMRider 4Did not answer",
    ]);
    expect(screen.getByRole("article", { name: "An order is not ready in time" })).toBeTruthy();
    const told = within(screen.getByRole("heading", { name: "What the customer was told" }).parentElement!).getAllByRole("listitem").map((li) => li.textContent);
    expect(told).toEqual(["2:11 PM It takes longerNot read yetIt should now arrive at about 2:46 PM", "2:02 PM Order acceptedReadIt should arrive at about 2:37 PM"]);
  });

  it("opens an answer from before the order watch", async () => {
    const { ready_by: _1, submitted_at: _2, late: _3, allergy_notes: _4, rider_changes: _5, ...old } = ORDER;
    answer = { order: { ...old, rider_id: null, rider_name: null }, events: [{ ...ANSWER.events[0]!, metadata: undefined as never }] };
    await show();
    expect(screen.getByText("Timeline")).toBeTruthy();
    for (const gone of ["Take a step for somebody else", "What the customer was told", "Riders who were asked", "Ledger entries"]) expect(screen.queryByText(gone)).toBeNull();
  });

  it("says why an order was called off, as the server puts it", async () => {
    answer = { ...ANSWER, order: { ...ORDER, status: "refunded", cancellation: { by: "shop", text: "The shop could not take it: the kitchen is closed." } }, moves: [], rider_actions: { choose: false, take_off: false } };
    await show();
    expect(screen.getByText("The shop could not take it: the kitchen is closed.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Take rider off" })).toBeNull();
    expect(screen.queryByLabelText("Rider")).toBeNull();
  });

  it("shows the ledger only when the server sends it", async () => {
    answer = { ...ANSWER, ledger: [] };
    await show();
    expect(screen.getByText("No postings yet")).toBeTruthy();
  });

  it("keeps the order on the screen when it can't be asked again, and can be asked again when there is nothing", async () => {
    const again = await show();
    onlineManager.setOnline(false); // the browser knows it, and says so instead of waiting
    api.admin.order.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    await again();
    expect((await screen.findByRole("status")).textContent).toBe("This order can't be checked right now. Trying again…");
    expect(screen.getByRole("heading", { name: "Order #AP3YAH" })).toBeTruthy();
    onlineManager.setOnline(true);
    cleanup();

    api.admin.order.mockRejectedValueOnce(new ApiError(404, "not_found", "Order not found"));
    render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><Suspense><OrderDetail params={params} /></Suspense></QueryClientProvider>);
    expect(await screen.findByText("Order not found")).toBeTruthy();
    fireEvent.click(press("Try again"));
    expect(await screen.findByRole("heading", { name: "Order #AP3YAH" })).toBeTruthy();
  });

  it("opens an incident about this order", async () => {
    await show();
    fireEvent.click(await screen.findByRole("button", { name: "Open an incident" }));
    fill("What is wrong?", "Shop on fire");
    fill("What should the team know or do?", "Call the customer");
    fireEvent.click(press("Tell the team"));
    await waitFor(() => expect(api.admin.openIncident).toHaveBeenCalledWith({ title: "Shop on fire", description: "Call the customer", priority: "normal", order_id: "o1" }));
  });
});

describe("a step for somebody else", () => {
  it("is one of those the server offers, needs a reason, and is sent once", async () => {
    await show();
    expect(options("Step")).toEqual(["Choose a step…", "The rider has collected it", "Cancel and refund the customer"]);
    expect(press("Apply").disabled).toBe(true);
    fill("Step", "picked_up");
    fill("Reason (required)", "  ");
    expect(press("Apply").disabled).toBe(true);
    fill("Reason (required)", " The shop confirmed it by phone ");
    const apply = press("Apply");
    fireEvent.click(apply);
    fireEvent.click(apply);
    await waitFor(() => expect(api.admin.order).toHaveBeenCalledTimes(2)); // it is read again
    expect(api.admin.transition.mock.calls).toEqual([["o1", {
      to: "picked_up", reason: "The shop confirmed it by phone", refund_amount_kobo: undefined, liability: undefined, confirmation: undefined,
    }]]);
    await waitFor(() => expect(screen.getByLabelText<HTMLTextAreaElement>("Reason (required)").value).toBe(""));
    expect(screen.getByLabelText<HTMLSelectElement>("Step").value).toBe("");
  });

  it("is over when it worked, also when the connection is lost before the page is read again", async () => {
    await show();
    fill("Step", "picked_up");
    fill("Reason (required)", "The shop said so");
    api.admin.transition.mockImplementationOnce(async () => {
      onlineManager.setOnline(false);
      api.admin.order.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
      return {};
    });
    fireEvent.click(press("Apply"));
    expect(await screen.findByText("This order can't be checked right now. Trying again…")).toBeTruthy();
    await waitFor(() => expect(screen.getByLabelText<HTMLSelectElement>("Step").disabled).toBe(false));
  });

  it("keeps what was written when the server says no", async () => {
    await show();
    fill("Step", "picked_up");
    fill("Reason (required)", "The shop said so");
    api.admin.transition.mockRejectedValueOnce(new ApiError(409, "invalid_transition", "This order has been cancelled meanwhile"));
    fireEvent.click(press("Apply"));
    expect(await screen.findByText("This order has been cancelled meanwhile")).toBeTruthy();
    expect(screen.getByLabelText<HTMLTextAreaElement>("Reason (required)").value).toBe("The shop said so");
    fill("Step", "refund_pending");
    expect(screen.queryByText("This order has been cancelled meanwhile")).toBeNull();
    expect(press("Apply").disabled).toBe(false);
  });

  it("can't be taken any more once the order has moved on", async () => {
    const again = await show();
    fill("Step", "picked_up");
    fill("Reason (required)", "The shop said so");
    expect(press("Apply").disabled).toBe(false);
    answer = { ...ANSWER, order: { ...ORDER, status: "picked_up" }, moves: [move("in_transit", "On the way")] };
    await again();
    await waitFor(() => expect(options("Step")).toEqual(["Choose a step…", "On the way"]));
    expect(press("Apply").disabled).toBe(true);
  });

  it("needs to know how the team can tell that the customer has the order", async () => {
    answer = { ...ANSWER, order: { ...ORDER, status: "in_transit" }, moves: [move("delivered", "Delivered", { needs_confirmation: true })] };
    await show();
    fill("Step", "delivered");
    fill("Reason (required)", "The rider's phone is dead");
    expect(press("Apply").disabled).toBe(true);
    expect(options("How do you know that the customer has it?")).toEqual(["Choose…", "They gave their code", "We called them", "They wrote to us", "There is a photo"]);
    fill("How do you know that the customer has it?", "called_customer");
    fill("What did they say?", "Yes");
    expect(press("Apply").disabled).toBe(true);
    fill("What did they say?", "She has it, all is well");
    fireEvent.click(press("Apply"));
    await waitFor(() => expect(api.admin.transition).toHaveBeenCalledWith("o1", expect.objectContaining({
      to: "delivered", confirmation: { kind: "called_customer", note: "She has it, all is well" },
    })));

    await waitFor(() => expect(screen.getByLabelText<HTMLSelectElement>("Step").value).toBe(""));
    fill("Step", "delivered");
    fill("Reason (required)", "The rider's phone is dead");
    fill("How do you know that the customer has it?", "code");
    expect(press("Apply").disabled).toBe(true);
    fill("The customer's code", " 4711 ");
    fireEvent.click(press("Apply"));
    await waitFor(() => expect(api.admin.transition).toHaveBeenLastCalledWith("o1", expect.objectContaining({ confirmation: { kind: "code", code: "4711" } })));
  });

  it("leaves who pays for a refund to the rules, unless the team knows better", async () => {
    answer = { ...ANSWER, order: { ...ORDER, status: "completed", completed_at: at("15:00") }, moves: [move("refund_pending", "Refund the customer", { needs_refund_amount: true })] };
    await show();
    fill("Step", "refund_pending");
    fill("Reason (required)", "Cold food");
    fill("Refund amount (₦, optional)", "0");
    expect(press("Apply").disabled).toBe(true);
    fill("Refund amount (₦, optional)", "");
    fireEvent.click(press("Apply"));
    await waitFor(() => expect(api.admin.transition).toHaveBeenCalledWith("o1", expect.objectContaining({ to: "refund_pending", refund_amount_kobo: undefined, liability: undefined })));
    await waitFor(() => expect(screen.getByLabelText<HTMLSelectElement>("Step").value).toBe(""));
    fill("Step", "refund_pending");
    fill("Reason (required)", "Cold food");
    fill("Refund amount (₦, optional)", "1500.50");
    fill("Who pays for it", "restaurant");
    fireEvent.click(press("Apply"));
    await waitFor(() => expect(api.admin.transition).toHaveBeenLastCalledWith("o1", expect.objectContaining({ refund_amount_kobo: 150_050, liability: "restaurant" })));
  });

  it("says how much goes back: what the customer's bank took back already is not paid twice", async () => {
    answer = { ...ANSWER, order: { ...ORDER, refund_total_kobo: 270_938 } };
    await show();
    fill("Step", "refund_pending");
    expect(screen.getByText(/so the customer is refunded in full \(₦5,000\)/)).toBeTruthy();
  });

  it("has no shop to pay for a package", async () => {
    answer = { ...ANSWER, order: { ...ORDER, vertical: "parcel", parcel: { size: "small" } } };
    await show();
    fill("Step", "refund_pending");
    expect(screen.getByText(/the customer is refunded in full \(₦7,709.38\)/)).toBeTruthy();
    expect(screen.queryByLabelText("Who pays for it")).toBeNull();
  });
});

describe("the rider of an order", () => {
  it("can be taken off with a reason, once", async () => {
    await show();
    fireEvent.click(await screen.findByRole("button", { name: "Take rider off" }));
    const box = within(screen.getByRole("dialog"));
    expect(box.getByText("Take Chidi Okafor off?")).toBeTruthy();
    const take = box.getByRole<HTMLButtonElement>("button", { name: "Take rider off" });
    expect(take.disabled).toBe(true);
    fireEvent.change(box.getByLabelText("Reason (required)"), { target: { value: "His bike broke down" } });
    api.admin.unassignRider.mockRejectedValueOnce(new ApiError(409, "invalid_transition", "Order has no rider to unassign before pickup"));
    fireEvent.click(take);
    expect(await box.findByText("Order has no rider to unassign before pickup")).toBeTruthy();
    fireEvent.click(take);
    fireEvent.click(take);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.admin.unassignRider.mock.calls).toEqual([["o1", "His bike broke down"], ["o1", "His bike broke down"]]); // the refused one, and one more
  });

  it("can be changed for another active one, those online first", async () => {
    await show();
    await screen.findByLabelText("Rider");
    expect(options("Rider")).toEqual([
      "Choose a rider…", "Emeka Eze · motorcycle · online · 0 active", "Musa Bello · motorcycle · online · 1 active", "Tunde Ade · motorcycle · offline · 0 active",
    ]);
    expect(press("Change rider").disabled).toBe(true);
    fill("Rider", "u4");
    const change = press("Change rider");
    fireEvent.click(change);
    fireEvent.click(change);
    await waitFor(() => expect(screen.getByLabelText<HTMLSelectElement>("Rider").value).toBe(""));
    expect(api.admin.assignRider.mock.calls).toEqual([["o1", "u4", undefined, undefined]]);
  });

  it("is assigned in spite of problems only after a second yes, and only the one it was about", async () => {
    await show();
    await screen.findByLabelText("Rider");
    fill("Rider", "u2");
    fill("Reason (optional)", "Closest one");
    api.admin.assignRider.mockRejectedValue(new ApiError(409, "rider_not_suitable", "Tunde Ade may not be right for this delivery. They are offline.", { problems: ["They are offline"] }));
    fireEvent.click(press("Change rider"));
    expect(await screen.findByText("Tunde Ade may not be right for this delivery")).toBeTruthy();
    expect(screen.getAllByText(/They are offline/)).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "Change rider" })).toBeNull();

    // Somebody else instead: the problems were not about them.
    fill("Rider", "u4");
    expect(screen.queryByText("They are offline")).toBeNull();
    fireEvent.click(press("Change rider"));
    await waitFor(() => expect(api.admin.assignRider).toHaveBeenLastCalledWith("o1", "u4", "Closest one", undefined));

    fill("Rider", "u2");
    fireEvent.click(press("Change rider"));
    fireEvent.click(await screen.findByRole("button", { name: "Assign anyway" }));
    const calls = api.admin.assignRider.mock.calls.length;
    const box = within(screen.getByRole("dialog"));
    expect(box.getByText("Give it to Tunde Ade anyway?")).toBeTruthy();
    fireEvent.click(box.getByRole("button", { name: "Go back" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(press("Assign anyway"));
    expect(api.admin.assignRider.mock.calls.length).toBe(calls); // nothing was sent yet
    api.admin.assignRider.mockResolvedValue({});
    fireEvent.click(press("Yes, assign them"));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.admin.assignRider.mock.calls.slice(calls)).toEqual([["o1", "u2", "Closest one", true]]);
  });

  it("shows any other refusal as it is, also after the second yes", async () => {
    await show();
    await screen.findByLabelText("Rider");
    fill("Rider", "u2");
    api.admin.assignRider.mockRejectedValueOnce(new ApiError(422, "validation_failed", "This is the rider's own order: someone else must deliver it"));
    fireEvent.click(press("Change rider"));
    expect(await screen.findByText("This is the rider's own order: someone else must deliver it")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Assign anyway" })).toBeNull();

    api.admin.assignRider.mockRejectedValueOnce(new ApiError(409, "rider_not_suitable", "Not right for it", { problems: ["They are offline"] }));
    fireEvent.click(press("Change rider"));
    fireEvent.click(await screen.findByRole("button", { name: "Assign anyway" }));
    api.admin.assignRider.mockRejectedValueOnce(new ApiError(409, "invalid_transition", "The order was collected just now"));
    fireEvent.click(press("Yes, assign them"));
    expect(await within(screen.getByRole("dialog")).findByText("The order was collected just now")).toBeTruthy();
  });

  it("is looked for: says since when, and that nobody was found", async () => {
    answer = { ...ANSWER, order: { ...ORDER, status: "ready_for_pickup", rider_id: null, rider_name: null, dispatch_attempts: 3 }, rider_actions: { choose: true, take_off: false } };
    await show();
    expect(screen.getByText("No rider yet. We have been looking since 2:03 PM, and 3 searches found nobody.")).toBeTruthy();
    expect(await screen.findByRole("button", { name: "Assign rider" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Take rider off" })).toBeNull();
  });

  it("is told that a change counts for the whole trip", async () => {
    answer = { ...ANSWER, order: { ...ORDER, trip_id: "t1" } };
    await show();
    expect(await screen.findByText(/This order is part of a trip/)).toBeTruthy();
  });

  it("does not exist for an order that the customer collects", async () => {
    answer = { ...ANSWER, order: { ...ORDER, status: "ready_for_pickup", fulfillment: "pickup", rider_id: null, rider_name: null }, offers: [] };
    await show();
    expect(screen.queryByRole("heading", { name: "Rider" })).toBeNull();
  });

  it("can be asked for again when the list of riders could not be read", async () => {
    onlineManager.setOnline(false);
    api.admin.riders.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    await show();
    expect(await screen.findByText("We couldn't reach Yummy Chops.")).toBeTruthy();
    fireEvent.click(press("Try again"));
    expect(await screen.findByLabelText("Rider")).toBeTruthy();
  });
});

describe("a role that may only read orders", () => {
  it("sees everything, but is offered nothing that the server would refuse", async () => {
    permissions = ["orders:read_all"];
    answer = { ...ANSWER, moves: [], alerts: [], rider_actions: { choose: false, take_off: false } };
    await show();
    await act(() => new Promise((done) => setTimeout(done, 20)));
    expect(screen.getByText("Riders who were asked")).toBeTruthy();
    expect(screen.queryAllByRole("button")).toEqual([]);
    expect(screen.queryByLabelText("Step")).toBeNull();
    expect(api.admin.riders).not.toHaveBeenCalled();
  });
});
