import { ApiError, type OrderMove, type RefundLine } from "@gudmeal/api-client";
import { onlineManager, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense, type ReactNode } from "react";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

const today = new Date().toLocaleDateString("en-CA", { timeZone: "Africa/Lagos" });
/** A time of today in Lagos. */
const at = (time: string) => new Date(`${today}T${time}:00+01:00`).toISOString();
const event = (id: string, from: string | null, to: string, actor: string, time: string, metadata: object = {}, reason: string | null = null, by_name: string | null = null) =>
  ({ id, order_id: "o1", from_status: from, to_status: to, actor_type: actor, actor_id: actor === "system" ? "dispatch" : `${actor}-1`, by_name, reason, at: at(time), metadata });
const move = (to: string, label: string, more: object = {}) => ({ to, label, needs_refund_amount: false, needs_confirmation: false, ...more }) as OrderMove;
const offer = (n: number, over: object) => ({
  id: `o1-${n}`, rider_id: `u${n}`, rider_name: `Rider ${n}`, status: "declined", offered_at: at("14:05"), responded_at: at("14:06"), accepted_at: null,
  distance_km: 1.24, reason: null, by: null, ...over,
});
const ORDER = {
  id: "o1", short_code: "AP3YAH", vertical: "food", status: "rider_assigned", fulfillment: "delivery", channel: "web", restaurant_id: "r1", restaurant_name: "Jollof Junction",
  customer_id: "c1", customer_name: "Ada Obi", customer_phone: "+2348011111111", rider_id: "u1", rider_name: "Chidi Okafor", rider_phone: "+2348000000200",
  rider_vehicle: "motorcycle", rider_changes: 1, search_since: at("14:03"), dispatch_attempts: 0, breakdown: { total_kobo: 770_938 }, refund_total_kobo: 0,
  lines: [{ item_id: "i1", name: "Dodo", quantity: 1, line_total_kobo: 150_000 }], allergy_notes: ["peanuts"], delivery_address: null, scheduled_for: null, settlement: null,
  created_at: at("14:00"), submitted_at: at("14:01"), accepted_at: at("14:02"), prep_minutes: 35, prep_promised_minutes: 20, ready_by: at("14:37"),
  rider_assigned_at: at("14:07"), promised_delivery_at: at("14:37"), told_delivery_at: at("14:46"), estimated_delivery_at: at("14:47"),
  ready_at: null, picked_up_at: null, delivered_at: null, completed_at: null, late: true, cancellation: null, parcel: null, waybill: null, trip_id: null,
  payment: { provider: "paystack", reference: "YC-1", status: "paid", paid_at: at("14:01") },
};
const PARCEL = {
  pickup: { name: "Tunde Bello", phone: "+2348022222222", line1: "3 Allen Avenue", area: "Ikeja", city: "Lagos", location: { lat: 6.6, lng: 3.35 }, instructions: "Ask at the gate" },
  dropoff: { name: "Ngozi Eze", phone: "+2348033333333", line1: "12 Admiralty Way", area: "Lekki Phase 1", city: "Lagos", location: { lat: 6.43, lng: 3.48 }, instructions: null },
  size: "small", category: "documents", description: "Birth certificate", city: "Lagos",
};
/** To another city: a rider collects it, and it is brought to the door there. */
const WAYBILL = {
  tracking_code: "YCW22222222", carrier_name: "GIG Logistics", trip_reference: "LAG-7", origin_city_name: "Lagos", destination_city_name: "Abuja",
  origin_hub_name: "Ojota hub", destination_hub_name: "Utako hub", destination_hub_address: "4 Okonjo Iweala Way", first_mile: "pickup", last_mile: "door",
  sender: { name: "Tunde Bello", phone: "+2348022222222", line1: "3 Allen Avenue", area: "Ikeja", instructions: null },
  recipient: { name: "Ngozi Eze", phone: "+2348033333333", line1: "9 Aminu Kano Crescent", area: "Wuse 2", instructions: "Call first" },
  size: "medium", weight_kg: 4.5, category: "other", description: "", eta_from: "2026-12-28", eta_to: "2026-12-30", stage: "departed", milestones: [],
  first_mile_order_id: "o7", last_mile_order_id: null,
};
const ANSWER = {
  order: ORDER as object,
  events: [
    event("e1", "submitted_to_restaurant", "restaurant_accepted", "restaurant", "14:02", { prep_minutes: 20 }),
    event("e2", "rider_assigned", "preparing", "staff", "14:04", { unassigned_rider: "u9", rider_name: "Musa Bello", by: "staff" }, "His bike broke down", "Super Admin"),
    event("e3", "preparing", "rider_assigned", "staff", "14:07", { rider_name: "Chidi Okafor", manual: true }),
    event("e4", "rider_assigned", "rider_assigned", "restaurant", "14:10", { note: "more_time", minutes: 15 }),
    event("e5", "rider_assigned", "rider_assigned", "system", "14:11", { note: "late_told", arrives_at: at("14:46") }),
    event("e6", "rider_assigned", "rider_assigned", "rider", "14:20", { note: "arrived_at_shop", rider_name: "Chidi Okafor", noticed: true }, null, "Chidi Okafor"),
    event("e7", "rider_assigned", "rider_assigned", "rider", "14:25", { note: "problem_reported", kind: "shop_not_ready" }),
    event("e8", "rider_assigned", "rider_assigned", "system", "14:26", { note: "something_new" }),
    { ...event("e9", "rider_assigned", "rider_assigned", "restaurant", "14:27", { note: "sold_out" }), kind: "note", text: "Dodo is sold out. You get ₦1,500 back" },
    { ...event("e10", "rider_assigned", "rider_assigned", "system", "14:28", { note: "charged_back", amount_kobo: 770_938 }), kind: "note", text: null }, // not for the customer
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
    { id: "n1", title: "It takes longer", body: "It should now arrive at about 2:46 PM", created_at: at("14:11"), queued_at: at("14:11"), sent: {} as Record<string, string>, read_at: null },
    { id: "n2", title: "Order accepted", body: "It should arrive at about 2:37 PM", created_at: at("14:02"), queued_at: at("14:02"), sent: {} as Record<string, string>, read_at: at("14:03") },
  ],
};
type Answer = Partial<Omit<typeof ANSWER, "order">> & { order: object; ledger?: object[]; refunds?: object[]; payments?: object[]; requests?: object[] };
const rider = (uid: string, name: string, over: object = {}) => ({ uid, name, vehicle: "motorcycle", status: "active", is_online: true, active_order_ids: [], ...over });
const RIDERS = [
  rider("u1", "Chidi Okafor"), rider("u2", "Tunde Ade", { is_online: false }), rider("u3", "Musa Bello", { active_order_ids: ["o9"] }),
  rider("u4", "Emeka Eze"), rider("u5", "Suspended Sam", { status: "suspended" }),
];
/** What the refund rules give back for this order, before and after it is completed. */
function proposal(code?: string, lines: RefundLine[] = []) {
  const open = !(answer.order as typeof ORDER).completed_at;
  const reasons = open
    ? [{ code: "cancelled_after_accept", label: "Cancelled after the shop accepted", about_items: false }, { code: "no_rider", label: "No rider was found", about_items: false }]
    : [{ code: "missing_item", label: "Something was missing", about_items: true }, { code: "other", label: "Something else", about_items: false }];
  const reason_code = code ?? (open ? "cancelled_after_accept" : "other");
  const amount = open ? 770_938 : 150_000;
  return {
    reason_code, in_full: open, reasons, lines: [{ line: 0, name: "Dodo", quantity: 1, left: 1, paid_kobo: 150_000 }], paid: {}, left: {}, left_kobo: 770_938,
    plan: { reason_code, amount_kobo: amount, parts: { food: amount }, lines, liability: "platform", auto: false, shop_kobo: 0, rider_kobo: 0 },
  };
}
let answer: Answer = ANSWER;
let permissions: string[] = [];
const OPERATIONS = ["orders:read_all", "orders:intervene", "dispatch:manual", "riders:manage", "support:manage"];
const api = {
  me: { get: vi.fn(async () => ({ permissions })) },
  admin: {
    order: vi.fn(async (_id: string) => answer),
    riders: vi.fn(async () => RIDERS),
    transition: vi.fn(async (_id: string, _body: object) => ({})),
    refundProposal: vi.fn(async (_id: string, code?: string, lines?: RefundLine[]) => proposal(code, lines)),
    assignRider: vi.fn(async (_id: string, _uid: string, _reason?: string, _override?: boolean) => ({})),
    unassignRider: vi.fn(async (_id: string, _reason: string) => ({})),
    openIncident: vi.fn(async (_body: object) => ({})),
    updateAlert: vi.fn(async (_id: string, _body: object) => ({})),
    orderPhoto: vi.fn(async (_id: string) => new Blob(["photo"])),
    excludeFromScore: vi.fn(async (_id: string, _excluded: boolean, _reason?: string) => ({})),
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
/** With several of them, `which` one: the page is behind the dialog. */
const fill = (label: string, value: string, which = 0) => fireEvent.change(screen.getAllByLabelText(label)[which]!, { target: { value } });
const options = (label: string) => within(screen.getByLabelText(label)).getAllByRole("option").map((o) => o.textContent);
const dialog = () => within(screen.getByRole("dialog"));

beforeAll(() => {
  URL.createObjectURL = vi.fn(() => "blob:door");
  URL.revokeObjectURL = vi.fn();
});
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
      expect.stringMatching(/2:02 PMAcceptedby the shopready in 20 minutes$/), // nobody knows the name: no piece of an id instead
      expect.stringMatching(/2:04 PMPreparingby our team \(Super Admin\)Musa Bello was taken off“His bike broke down”$/),
      expect.stringMatching(/2:07 PMRider assignedby our teamChidi Okafor, chosen by our team$/),
      expect.stringMatching(/2:10 PMThe shop needs 15 more minutesby the shop$/),
      expect.stringMatching(/2:11 PMThe customer was told that it arrives at about 2:46 PMby the system$/),
      expect.stringMatching(/2:20 PMChidi Okafor is at the pickup \(seen by their position\)by the rider \(Chidi Okafor\)$/),
      expect.stringMatching(/2:25 PMThe rider reported a problem: the shop is not readyby the rider$/),
      expect.stringMatching(/2:26 PMsomething newby the system$/),
      // What this page has no words for is told as the customer reads it, if they do.
      expect.stringMatching(/2:27 PMDodo is sold out. You get ₦1,500 backby the shop$/),
      expect.stringMatching(/2:28 PMThe customer's bank took ₦7,709\.38 backby the system$/),
    ]);
  });

  it("says who marked it ready, and why when that was our team", async () => {
    answer = { ...ANSWER, events: [
      event("e1", "rider_assigned", "rider_assigned", "restaurant", "14:30", { note: "ready" }),
      event("e2", "rider_assigned", "rider_assigned", "staff", "14:31", { note: "ready" }, "The kitchen says it is packed", "Super Admin"),
    ] };
    await show();
    const steps = within(screen.getByRole("heading", { name: "Timeline" }).parentElement!).getAllByRole("listitem").map((li) => li.textContent);
    expect(steps).toEqual([
      expect.stringMatching(/2:30 PMThe shop marked it readyby the shop$/),
      expect.stringMatching(/2:31 PMOur team marked it readyby our team \(Super Admin\)“The kitchen says it is packed”$/),
    ]);
  });

  it("shows the times, the people to call, who was asked, the alerts and what the customer was told", async () => {
    await show();
    expect(screen.getByText("Late")).toBeTruthy();
    expect(screen.getByText("Allergies: peanuts")).toBeTruthy();
    const time = (what: string) => screen.getByText(what).nextElementSibling!.textContent;
    expect(["Placed", "Should be ready", "Promised for", "The customer expects it", "We expect it"].map(time)).toEqual([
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

  it("says by which other ways the customer heard of it, and when", async () => {
    const [late, accepted] = ANSWER.notices;
    answer = { ...ANSWER, notices: [
      { ...late!, sent: { whatsapp: at("14:13"), email: at("14:11"), sms: at("14:12") } }, { ...accepted!, sent: { post: at("14:02") } }, // from a newer server
      { ...accepted!, id: "n3", sent: undefined as never }, // and from an older one
    ] };
    await show();
    expect(screen.getAllByText(/^Also by /).map((line) => line.textContent)).toEqual([
      "Also by e-mail 2:11 PM · text message 2:12 PM · WhatsApp 2:13 PM", "Also by post 2:02 PM",
    ]);
  });

  it("no longer expects an order that is over", async () => {
    for (const over of [{ status: "refunded" }, { status: "cancelled" }, { status: "completed", delivered_at: at("14:44") }]) {
      answer = { ...ANSWER, order: { ...ORDER, ...over } };
      await show();
      expect(screen.queryByText("We expect it")).toBeNull();
      expect(screen.getByText("The customer expected it").nextElementSibling!.textContent).toBe("2:46 PM");
      cleanup();
    }
  });

  it("shows the last five riders who were asked, below what happened, and all of them when somebody wants to see them", async () => {
    answer = { ...ANSWER, offers: Array.from({ length: 100 }, (_, n) => offer(n, { status: "expired" })) };
    await show();
    const card = screen.getByRole("heading", { name: "Riders who were asked" }).parentElement!;
    const names = () => within(card).getAllByRole("listitem").map((li) => li.querySelector("strong")!.textContent);
    expect(names()).toEqual(["Rider 0", "Rider 1", "Rider 2", "Rider 3", "Rider 4"]);
    const timeline = screen.getByRole("heading", { name: "Timeline" }).parentElement!;
    expect(timeline.compareDocumentPosition(card) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    fireEvent.click(press("Show all 100"));
    expect(names()).toHaveLength(100);
    expect(screen.queryByRole("button", { name: /^Show all/ })).toBeNull();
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

  it("shows the ledger only when the server sends it, with the accounts in words and by their own names", async () => {
    answer = { ...ANSWER, ledger: [] };
    await show();
    expect(screen.getByText("No postings yet")).toBeTruthy();
    cleanup();
    const line = (direction: string, account: string, amount_kobo: number) => ({ kind: "payment", account, direction, amount_kobo });
    answer = { ...ANSWER, ledger: [
      line("debit", "cash:paystack", 770_938), line("credit", "liability:customer_funds", 770_938), line("debit", "liability:restaurant:demo-kitchen", 212_500),
      line("debit", "expense:delivery_subsidy", 5_000), line("credit", "something:else", 1_000),
    ] };
    await show();
    expect([...screen.getByRole("heading", { name: "Ledger entries" }).parentElement!.querySelectorAll("p")].map((p) => p.textContent)).toEqual([
      "Dr Our money at Paystackcash:paystack₦7,709.38", "Cr Customers' money, until their order is overliability:customer_funds₦7,709.38",
      "Dr Owed to the shop demo-kitchenliability:restaurant:demo-kitchen₦2,125", "Dr Delivery that cost more than it broughtexpense:delivery_subsidy₦50",
      "Cr something:elsesomething:else₦10",
    ]);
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

    const open = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><Suspense><OrderDetail params={params} /></Suspense></QueryClientProvider>);
    api.admin.order.mockRejectedValueOnce(new ApiError(503, "unavailable", "The server is busy"));
    open();
    expect(await screen.findByText("The server is busy")).toBeTruthy();
    fireEvent.click(press("Try again"));
    expect(await screen.findByRole("heading", { name: "Order #AP3YAH" })).toBeTruthy();
    cleanup();

    api.admin.order.mockRejectedValueOnce(new ApiError(404, "not_found", "Order not found"));
    open();
    expect(await screen.findByText("This order does not exist")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull(); // it would not be there the second time either
    expect(screen.getByRole("link", { name: "All orders" }).getAttribute("href")).toBe("/orders");
  });

  it("opens an incident about this order", async () => {
    await show();
    fireEvent.click(await screen.findByRole("button", { name: "Open an incident" }));
    fill("What is wrong?", "Shop on fire");
    fill("What should the team know or do?", "Call the customer");
    fireEvent.click(press("Tell the team"));
    expect((await screen.findByRole("status")).textContent).toBe("The whole team sees your incident now: Shop on fire");
    expect(api.admin.openIncident.mock.calls).toEqual([[{ title: "Shop on fire", description: "Call the customer", priority: "normal", order_id: "o1" }]]);
  });
});

describe("who and what an order is about", () => {
  const about = () => screen.queryAllByRole("link", { name: /^About / }).map((link) => [link.textContent, link.getAttribute("href")]);

  it("leads to the pages of the shop, the customer and the rider, for those who may see them", async () => {
    permissions = ["orders:read_all", "users:read"];
    await show();
    await waitFor(() => expect(about()).toEqual([["About Ada Obi", "/customers/c1"]]));
    cleanup();
    permissions = [...OPERATIONS, "restaurants:manage", "users:read"];
    await show();
    await waitFor(() => expect(about()).toEqual([["About Jollof Junction", "/restaurants/r1"], ["About Ada Obi", "/customers/c1"], ["About Chidi Okafor", "/riders/u1"]]));
    cleanup();
    answer = { ...ANSWER, order: { ...ORDER, vertical: "parcel", parcel: PARCEL } }; // a package has no shop
    await show();
    await waitFor(() => expect(about()).toEqual([["About Ada Obi", "/customers/c1"], ["About Chidi Okafor", "/riders/u1"]]));
  });

  const card = (name = "Order") => screen.getByRole("heading", { name }).parentElement!;
  const calls = () => within(card()).getAllByRole("link").filter((a) => a.getAttribute("href")!.startsWith("tel:")).map((a) => [a.textContent!.trim(), a.getAttribute("href")]);

  it("is an order from a shop that a rider brings: nothing more to say about its kind", async () => {
    answer = { ...ANSWER, order: { ...ORDER, delivery_address: { line1: "5 Bourdillon Road", area: "Ikoyi", instructions: "Blue gate" } } };
    await show();
    expect(card().textContent).toMatch(/^OrderJollof Junction → Ada Obi/);
    expect(card().textContent).toContain("5 Bourdillon Road, Ikoyi“Blue gate”");
    expect(card().textContent).not.toMatch(/package|waybill|group|collects|gets it|trip/i);
  });

  it("says which door it is, and whom the rider calls when that is not the customer's own number", async () => {
    const to = { line1: "5 Bourdillon Road", area: "Ikoyi", building: "Flat 3", estate: "Chevron Estate", gate: "the second one", instructions: "Ask for Mummy", contact_phone: "+2348044444444" };
    answer = { ...ANSWER, order: { ...ORDER, delivery_address: to } };
    const again = await show();
    expect(card().textContent).toContain("5 Bourdillon Road, IkoyiFlat 3, Chevron Estate, Gate: the second one“Ask for Mummy”");
    const customer = ["Call the customer: +2348011111111", "tel:+2348011111111"];
    expect(calls()).toEqual([customer, ["Call whoever gets it: +2348044444444", "tel:+2348044444444"]]);
    answer = { ...ANSWER, order: { ...ORDER, delivery_address: { line1: "5 Bourdillon Road", area: null, contact_phone: "0801 111 1111" } } }; // their own, written in another way
    await again();
    await waitFor(() => expect(calls()).toEqual([customer]));
    expect(within(card()).getByText("5 Bourdillon Road")).toBeTruthy();
  });

  it("says that friends pay their own parts, that the customer collects it, and that it comes with others", async () => {
    for (const [over, words] of [
      [{ group_order_id: "g1", paid_by_shares: true }, "A group order: each friend pays their own part."], [{ group_order_id: "g1" }, "A group order."],
      [{ fulfillment: "pickup" }, "The customer collects it at the shop."], [{ trip_id: "t1" }, "Part of a trip: one rider brings several orders of this customer together."],
      [{ group_order_id: "g1", paid_by_shares: true, fulfillment: "pickup" }, "A group order: each friend pays their own part. The customer collects it at the shop."],
    ] as const) {
      answer = { ...ANSWER, order: { ...ORDER, ...over } };
      await show();
      expect(within(card()).getByText(words)).toBeTruthy();
      cleanup();
    }
  });

  it("says of a package who hands it over and who gets it, where, and how to call them", async () => {
    answer = { ...ANSWER, order: {
      ...ORDER, vertical: "parcel", restaurant_name: "Package from Tunde Bello", lines: [], parcel: PARCEL,
      delivery_address: { line1: "12 Admiralty Way", area: "Lekki Phase 1", building: "House 5", gate: "the blue one", instructions: null, contact_phone: "+2348033333333" },
    } };
    await show();
    const { textContent: said } = card();
    expect(said).toMatch(/^OrderPackage from Tunde Bello, ordered by Ada Obi/); // it does not go to them
    expect(said).toContain("A packageWhat it is: small, documents, “Birth certificate”");
    expect(said).toContain("Handed over by: Tunde Bello3 Allen Avenue, Ikeja, Lagos“Ask at the gate”");
    expect(said).toContain("Who gets it: Ngozi Eze12 Admiralty Way, Lekki Phase 1, LagosHouse 5, Gate: the blue one");
    expect(["12 Admiralty Way", "House 5"].map((once) => said!.split(once).length)).toEqual([2, 2]);
    expect(calls()).toEqual([
      ["Call Tunde Bello: +2348022222222", "tel:+2348022222222"], ["Call Ngozi Eze: +2348033333333", "tel:+2348033333333"], ["Call the customer: +2348011111111", "tel:+2348011111111"],
    ]);
  });

  it("says of a waybill where it is, who carries it and who gets it, and leads to its riders", async () => {
    const order = { ...ORDER, vertical: "waybill", restaurant_name: "Waybill to Abuja", lines: [], rider_id: null, progress: { step: 2, total_steps: 5, label: "On the way to Abuja" } };
    answer = { ...ANSWER, order: { ...order, waybill: WAYBILL } };
    await show();
    const { textContent: said } = card();
    expect(said).toContain("A waybill: a package to another cityTracking number: YCW22222222Now: On the way to AbujaWhat it is: medium, 4.5 kgCarrier: GIG Logistics, trip LAG-7");
    expect(said).toContain("Hubs: Ojota hub → Utako hubShould arrive: 28 Dec to 30 Dec");
    expect(said).toContain("Handed over by: Tunde Bello3 Allen Avenue, Ikeja, Lagos");
    expect(said).toContain("Who gets it: Ngozi Eze9 Aminu Kano Crescent, Wuse 2, Abuja“Call first”");
    expect(calls()).toHaveLength(3);
    expect(screen.getByRole("link", { name: "The rider who collects it" }).getAttribute("href")).toBe("/orders/o7");
    expect(screen.queryByRole("link", { name: "The rider who brings it" })).toBeNull(); // not yet
    cleanup();
    answer = { ...ANSWER, order: { ...order, fulfillment: "pickup", waybill: { ...WAYBILL, first_mile: "dropoff", last_mile: "collect", first_mile_order_id: null, eta_to: "2026-12-28" } } };
    await show();
    expect(card().textContent).toContain("Handed over by: Tunde BelloAt the hub: Ojota hub");
    expect(card().textContent).toContain("Who gets it: Ngozi EzeAt the hub: Utako hub, 4 Okonjo Iweala Way");
    expect(card().textContent).toContain("Should arrive: 28 DecHanded");
    expect(card().textContent).not.toContain("at the shop"); // nobody collects a waybill there
  });

  it("tells of a waybill where the package was, also between the steps of the order, and says only one thing about where it is", async () => {
    const at_hub = (stage: string, time: string, hub_id: string | null, note: string | null = null) => ({ stage, at: at(time), hub_id, note });
    const waybill = {
      ...WAYBILL, first_mile: "dropoff", last_mile: "collect", origin_hub_id: "h1", destination_hub_id: "h2", stage: "ready_for_collection",
      milestones: [
        at_hub("awaiting_dropoff", "14:01", "h1"), at_hub("at_origin_hub", "14:20", "h1"), at_hub("departed", "15:00", "h1", "Trip LAG-7"),
        at_hub("at_destination_hub", "18:00", "h2"), at_hub("ready_for_collection", "18:01", "h2"),
      ],
    };
    const label = "Ready for collection at Utako hub";
    const steps = () => within(screen.getByRole("heading", { name: "Timeline" }).parentElement!).getAllByRole("listitem").map((li) => li.textContent);
    const events = [event("e1", "pending_payment", "paid", "system", "14:00"), event("e2", "paid", "in_transit", "staff", "14:20", {}, "Received at Ojota hub", "Hub Agent")];
    const order = { ...ORDER, vertical: "waybill", status: "in_transit", lines: [], rider_id: null, progress: { step: 4, total_steps: 5, label } };
    answer = { ...ANSWER, order: { ...order, waybill }, events };
    await show();
    expect(screen.queryByText("On the way")).toBeNull();
    expect(screen.getAllByText(label)).toHaveLength(3); // beside the code, at "Now", and in the timeline
    expect(steps()).toEqual([
      expect.stringMatching(/2:00 PMPaidby the system$/), expect.stringMatching(/2:01 PMDrop off at Ojota hub$/),
      expect.stringMatching(/2:20 PMAt the Lagos hubby our team \(Hub Agent\)“Received at Ojota hub”$/), // one line, not two
      expect.stringMatching(/3:00 PMOn the way to AbujaOjota hubTrip LAG-7$/), expect.stringMatching(/6:00 PMArrived in AbujaUtako hub$/),
      expect.stringMatching(/6:01 PMReady for collection at Utako hub$/),
    ]);
    cleanup();
    answer = {
      ...ANSWER, order: { ...order, status: "delivered", waybill: { ...waybill, milestones: [at_hub("out_for_delivery", "18:10", "h2"), at_hub("delivered", "18:40", "h2", "Delivered by Musa")] } },
      events: [event("e3", "in_transit", "delivered", "system", "18:40")],
    };
    await show();
    expect(steps()).toEqual([expect.stringMatching(/6:10 PMOut for deliveryUtako hub$/), expect.stringMatching(/6:40 PMDeliveredby the systemDelivered by Musa$/)]);
  });

  it("leads from a rider's job for a waybill to the waybill, which has the money", async () => {
    answer = { ...ANSWER, order: {
      ...ORDER, vertical: "parcel", restaurant_name: "Waybill YCW22222222 (to the hub)", lines: [], parcel: PARCEL, leg_of: "o6",
      payment: { provider: "internal", reference: null, status: "unpaid", paid_at: null }, settlement: { commission_bps: 0, commission_kobo: 0, restaurant_earning_kobo: 0, rider_pay_kobo: 120_000 },
    } };
    await show();
    expect(within(card()).getByText("A rider's job for a waybill")).toBeTruthy();
    expect(screen.getByRole("link", { name: "The waybill itself, with its money" }).getAttribute("href")).toBe("/orders/o6");
    expect(card("Money split").textContent).toBe("Money splitRider pay: ₦1,200"); // and it is not "not paid yet"
  });

  it("says whether it is paid, also to those who may not see its payments", async () => {
    const settlement = { commission_bps: 1500, commission_kobo: 97_500, restaurant_earning_kobo: 552_500, rider_pay_kobo: 80_000 };
    answer = { ...ANSWER, order: { ...ORDER, settlement } };
    await show();
    expect(card("Money split").textContent).toBe("Money splitCommission (15.0%): ₦975Shop earning: ₦5,525Rider pay: ₦800Payment YC-1: Paid 2:01 PM");
    cleanup();
    for (const [status, words] of [["unpaid", "Not paid yet"], ["pending", "Not paid yet"], ["failed", "Did not go through"], ["refunded", "Paid back"], ["partially_refunded", "Paid back in part"]] as const) {
      answer = { ...ANSWER, order: { ...ORDER, payment: { ...ORDER.payment, status, paid_at: null } }, payments: [] };
      await show();
      expect(card("Money split").textContent).toBe(`Money splitPayment YC-1: ${words}`);
      cleanup();
    }
    // Whoever may see them reads each one, in the words of the Payments page.
    answer = { ...ANSWER, payments: [{ id: "p1", reference: "YC-1", status: "abandoned" }, { id: "p2", reference: "YC-2", status: "succeeded" }, { id: "p3", reference: "YC-3", status: "flagged" }] };
    await show();
    expect(card("Money split").textContent).toBe("Money splitPayment YC-1: Not paidPayment YC-2: PaidPayment YC-3: Flagged");
  });

  it("does not show what was planned as what somebody got when the money went back", async () => {
    const settlement = { commission_bps: 1500, commission_kobo: 97_500, restaurant_earning_kobo: 552_500, rider_pay_kobo: 80_000 };
    const ledger = [{ kind: "refund", account: "liability:restaurant:r1", direction: "debit", amount_kobo: 212_500 }];
    const planned = "Commission (15.0%): ₦975Shop earning: ₦5,525Rider pay: ₦800";
    const said = async (over: object, more: object = {}) => {
      answer = { ...ANSWER, order: { ...ORDER, settlement, ...over }, ...more };
      await show();
      const { textContent } = card("Money split");
      cleanup();
      return textContent!.replace(/^Money split/, "").replace(/Payment YC-1.*$/, "");
    };
    const paidBack = { payment: { ...ORDER.payment, status: "refunded" } };
    expect(await said({ status: "refunded", refund_total_kobo: 770_938, ...paidBack }, { ledger })).toBe(`Planned before the money went back${planned}What was really paid: see the ledger entries`);
    expect(await said({ status: "partially_refunded", refund_total_kobo: 250_000, ...paidBack })).toBe(
      `Planned before the money went back${planned}What was really paid is in the books. Finance can look it up.`,
    );
    expect(await said({ status: "refund_pending" })).toMatch(/^Planned before the refundCommission/);
    expect(await said({ status: "completed", refund_total_kobo: 770_938 })).toMatch(/^Planned before the money went back/); // their bank took it back
    expect(await said({ status: "cancelled", payment: { ...ORDER.payment, status: "unpaid" } })).toBe(""); // nobody paid: nothing to split
    expect(await said({ status: "completed" })).toBe(planned);
  });

  it("says why the total is less than what was paid, and what was refunded only when something was", async () => {
    const change = (state: string, refund_kobo: number) => ({ id: state, item_id: "i1", name: "Dodo", options: [], quantity: 1, replacement: null, allergies: [], note: null, state, asked_at: at("14:05"), answered_at: at("14:06"), refund_kobo, text: "Dodo is off the order" });
    const refund = (status: string) => ({ id: "f1", amount_kobo: 205_375, reason: "", reason_code: "item_removed", reason_label: "Something was sold out", status, created_at: at("14:06"), requested_by: "system", decided_by: null });
    const total = () => within(card()).getByText(/^Total/).textContent;
    await show();
    expect(total()).toBe("Total ₦7,709.38");
    cleanup();
    const changes = [change("removed", 150_000), change("accepted", 55_375), change("waiting", 0)];
    answer = { ...ANSWER, order: { ...ORDER, changes }, refunds: [refund("succeeded")] };
    await show();
    expect(total()).toBe("Total ₦7,709.38 (₦2,053.75 went back for what was sold out)");
    cleanup();
    answer = { ...ANSWER, order: { ...ORDER, changes, refund_total_kobo: 100_000 }, refunds: [refund("processing")] };
    await show();
    expect(total()).toBe("Total ₦7,709.38 (₦2,053.75 goes back for what was sold out) · refunded ₦1,000");
  });

  it("has the rider's photo of what they handed over, which is fetched once and with our sign-in", async () => {
    answer = { ...ANSWER, order: { ...ORDER, status: "delivered", photo_at: at("14:50") } };
    const again = await show();
    expect((await screen.findByRole("img", { name: "What the rider handed over at the door" })).getAttribute("src")).toBe("blob:door");
    expect(screen.getByText(/^The rider took it on .*2:50 PM\.$/)).toBeTruthy();
    answer = { ...answer, order: { ...answer.order, status: "completed" } };
    await again();
    expect(await screen.findByText("Completed")).toBeTruthy();
    expect(api.admin.orderPhoto.mock.calls).toEqual([["o1"]]);
    cleanup();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:door");
  });
});

it("lists the refunds with what became of them, who asked and who decided, and leads on those who may decide", async () => {
  const refund = {
    id: "f1", amount_kobo: 150_000, reason: "No dodo in the bag", reason_label: "Something was missing", status: "succeeded", created_at: at("15:10"), completed_at: at("15:40"),
    requested_by: "u7", requested_by_name: "Tola Ade", decided_by: "u8", decided_by_name: "Ngozi Eze", decided_at: at("15:20"),
  };
  const refused = {
    ...refund, id: "f2", amount_kobo: 620_938, reason: "They want everything back", reason_label: null, status: "rejected", completed_at: null, requested_by: "customer", requested_by_name: null,
    decided_at: at("15:50"),
  };
  answer = { ...ANSWER, refunds: [{ ...refund, things: [{ name: "Dodo", quantity: 2 }, { name: "Chapman", quantity: 1 }] }, refused] };
  await show();
  expect(within(screen.getByRole("heading", { name: "Refunds" }).parentElement!).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
    "₦1,500Paid back3:40 PMSomething was missing: 2 × Dodo, 1 × ChapmanAsked for by Tola Ade, 3:10 PMDecided by Ngozi Eze, 3:20 PM",
    "₦6,209.38Not approvedThey want everything backAsked for by the customer, 3:10 PMDecided by Ngozi Eze, 3:50 PM",
  ]);
  await screen.findByRole("button", { name: "Open an incident" }); // their role is known by now
  expect(screen.queryByRole("link", { name: "Open the Refunds page" })).toBeNull();
  cleanup();
  permissions = [...OPERATIONS, "refunds:approve"];
  await show();
  expect((await screen.findByRole("link", { name: "Open the Refunds page" })).getAttribute("href")).toBe("/refunds");
  cleanup();
  for (const none of [[], undefined]) { // none, or somebody who may not ask for one
    answer = { ...ANSWER, refunds: none };
    await show();
    expect(screen.queryByRole("heading", { name: "Refunds" })).toBeNull();
    cleanup();
  }
});

it("shows what people wrote to us about it, the open ones first and above the refunds, so that nobody pays twice", async () => {
  const request = (id: string, over: object) => ({ id, reference: `HELP-${id}`, category_label: "Something is missing", status: "open", status_label: "Waiting for our team", created_at: at("15:00"), ...over });
  answer = { ...ANSWER, refunds: [], requests: [request("t2", { status: "resolved", status_label: "Solved", category_label: "It came late" }), request("t1", {})] };
  await show();
  const card = screen.getByRole("heading", { name: "Requests about this order" }).parentElement!;
  expect(within(card).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Something is missing HELP-t1Waiting for our team3:00 PM", "It came late HELP-t2Solved3:00 PM"]);
  expect((await within(card).findByRole("link", { name: "Something is missing HELP-t1" })).getAttribute("href")).toBe("/support/t1");
  expect(card.compareDocumentPosition(screen.getByRole("heading", { name: "Give money back" })) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  cleanup();
  permissions = ["orders:read_all"]; // finance: they have no page for requests
  await show();
  expect(within(screen.getByRole("heading", { name: "Requests about this order" }).parentElement!).queryByRole("link")).toBeNull();
});

describe("whether an order counts in its shop's figures", () => {
  const LEAVE_OUT = "Leave this order out of the shop's figures: order #AP3YAH";

  it("is changed with a reason, once, and can be changed back", async () => {
    permissions = [...OPERATIONS, "restaurants:manage"];
    await show();
    fireEvent.click(await screen.findByRole("button", { name: LEAVE_OUT }));
    const box = within(screen.getByRole("dialog", { name: "Leave order #AP3YAH out?" }));
    const leave = box.getByRole<HTMLButtonElement>("button", { name: "Leave it out" });
    fireEvent.change(box.getByLabelText("Why was it not the shop's fault?"), { target: { value: " a " } });
    expect(leave.disabled).toBe(true);
    fireEvent.change(box.getByLabelText("Why was it not the shop's fault?"), { target: { value: " The street was flooded " } });
    api.admin.excludeFromScore.mockRejectedValueOnce(new ApiError(422, "validation_failed", "This order does not count for a shop"));
    fireEvent.click(leave);
    expect(await box.findByText("This order does not count for a shop")).toBeTruthy();
    api.admin.excludeFromScore.mockImplementationOnce(async () => {
      answer = { ...ANSWER, order: { ...ORDER, not_counted: { reason: "The street was flooded", by: "u7", by_name: "Tola", at: at("15:05") } } };
      return {};
    });
    fireEvent.click(leave);
    fireEvent.click(leave);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.admin.excludeFromScore.mock.calls).toEqual([["o1", true, "The street was flooded"], ["o1", true, "The street was flooded"]]); // the refused one, and one more
    expect(screen.getByText(/^Does not count for the shop/).textContent).toBe("Does not count for the shop: “The street was flooded” (Tola, 3:05 PM)");

    api.admin.excludeFromScore.mockImplementationOnce(async () => { answer = ANSWER; return {}; });
    const again = press("Count it again: order #AP3YAH");
    fireEvent.click(again);
    fireEvent.click(again);
    await waitFor(() => expect(screen.queryByText(/^Does not count for the shop/)).toBeNull());
    expect(api.admin.excludeFromScore.mock.calls.slice(2)).toEqual([["o1", false]]);
    expect(press(LEAVE_OUT)).toBeTruthy();
    // What was pressed is another button now: the focus stays with this order instead of going to the top.
    await waitFor(() => expect(document.activeElement).toBe(press(LEAVE_OUT).closest('[tabindex="-1"]')));
  });

  it("is only there for those who look after the shops, and for an order that a shop got", async () => {
    for (const [allowed, over] of [
      [OPERATIONS, {}], [["restaurants:manage"], { vertical: "parcel", parcel: PARCEL }], [["restaurants:manage"], { submitted_at: null, accepted_at: null }],
    ] as const) {
      permissions = [...allowed];
      answer = { ...ANSWER, order: { ...ORDER, ...over } };
      await show();
      await act(() => new Promise((done) => setTimeout(done, 20)));
      expect(screen.queryByText("In the shop's figures")).toBeNull();
      cleanup();
    }
  });
});

describe("a step for somebody else", () => {
  it("is one of those the server offers, needs a reason, and is sent once", async () => {
    await show();
    expect(options("Step")).toEqual(["Choose a step…", "The rider has collected it"]); // a refund has a dialog of its own
    expect(press("Apply").disabled).toBe(true);
    fill("Step", "picked_up");
    fill("Reason (required)", "  ");
    expect(press("Apply").disabled).toBe(true);
    fill("Reason (required)", " The shop confirmed it by phone ");
    const apply = press("Apply");
    fireEvent.click(apply);
    fireEvent.click(apply);
    await waitFor(() => expect(api.admin.order).toHaveBeenCalledTimes(2)); // it is read again
    expect(api.admin.transition.mock.calls).toEqual([["o1", { to: "picked_up", reason: "The shop confirmed it by phone", confirmation: undefined }]]);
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
    answer = { ...ANSWER, moves: [...ANSWER.moves, move("disputed", "Stop it and look into it")] };
    await show();
    fill("Step", "picked_up");
    fill("Reason (required)", "The shop said so");
    api.admin.transition.mockRejectedValueOnce(new ApiError(409, "invalid_transition", "This order has been cancelled meanwhile"));
    fireEvent.click(press("Apply"));
    expect(await screen.findByText("This order has been cancelled meanwhile")).toBeTruthy();
    expect(screen.getByLabelText<HTMLTextAreaElement>("Reason (required)").value).toBe("The shop said so");
    fill("Step", "disputed");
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
});

describe("money back for the customer", () => {
  const COMPLETED = { ...ANSWER, order: { ...ORDER, status: "completed", completed_at: at("15:00") }, moves: [move("refund_pending", "Refund the customer", { needs_refund_amount: true })] };

  it("is asked for with the server's proposal, once, and the order is read again", async () => {
    answer = COMPLETED;
    await show();
    expect(screen.queryByLabelText("Step")).toBeNull(); // there is no other step
    fireEvent.click(press("Refund the customer"));
    await screen.findByLabelText("What happened?");
    expect(screen.getByRole("dialog", { name: "Refund the customer" })).toBeTruthy();
    fill("What happened?", "missing_item");
    fireEvent.click(screen.getByRole("checkbox", { name: /Dodo/ }));
    expect((await screen.findByLabelText<HTMLInputElement>("Amount (₦)")).value).toBe("1500");
    fill("Reason (required)", "No dodo in the bag");
    const ask = dialog().getByRole("button", { name: "Refund the customer" });
    fireEvent.click(ask);
    fireEvent.click(ask);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.admin.transition.mock.calls).toEqual([["o1", {
      to: "refund_pending", reason: "No dodo in the bag", reason_code: "missing_item", liability: "platform", lines: [{ line: 0, quantity: 1 }], refund_amount_kobo: 150_000,
    }]]);
    expect(api.admin.order).toHaveBeenCalledTimes(2);
  });

  it("stops an order that is not completed, and everything goes back", async () => {
    await show();
    fireEvent.click(press("Cancel and refund the customer"));
    expect((await screen.findByText(/The order stops/)).textContent).toBe("The order stops. Everything goes back to whoever paid it: ₦7,709.38.");
    fill("What happened?", "no_rider");
    await screen.findByText(/The order stops/);
    fill("Reason (required)", "All riders are stuck in the flood", 1);
    fireEvent.click(dialog().getByRole("button", { name: "Cancel and refund the customer" }));
    await waitFor(() => expect(api.admin.transition).toHaveBeenCalledWith("o1", {
      to: "refund_pending", reason: "All riders are stuck in the flood", reason_code: "no_rider", liability: "platform",
    }));
  });

  it("has no shop to pay for a package", async () => {
    answer = { ...ANSWER, order: { ...ORDER, vertical: "parcel", parcel: PARCEL } };
    await show();
    fireEvent.click(press("Cancel and refund the customer"));
    await screen.findByText(/The order stops/);
    expect(screen.queryByLabelText("Who bears it")).toBeNull();
  });

  it("keeps what was typed when the order moves on, and says what went wrong also when the dialog was closed", async () => {
    answer = COMPLETED;
    const again = await show();
    fireEvent.click(press("Refund the customer"));
    await screen.findByLabelText("What happened?");
    fill("What happened?", "other");
    await screen.findByLabelText("Amount (₦)");
    fill("Reason (required)", "Cold food");
    answer = { ...COMPLETED, moves: [] };
    await again();
    expect(screen.getByLabelText<HTMLTextAreaElement>("Reason (required)").value).toBe("Cold food");

    let refuse: (error: Error) => void = () => undefined;
    api.admin.transition.mockImplementationOnce(() => new Promise((_, fail) => { refuse = fail; }));
    fireEvent.click(dialog().getByRole("button", { name: "Refund the customer" }));
    fireEvent.click(dialog().getByRole("button", { name: "Close" })); // while it is on its way
    expect(screen.queryByRole("dialog")).toBeNull();
    await waitFor(() => expect(api.admin.transition).toHaveBeenCalledTimes(1));
    await act(async () => refuse(new ApiError(409, "invalid_transition", "This order was refunded meanwhile")));
    expect(await screen.findByText("This order was refunded meanwhile")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Refund the customer" })).toBeNull();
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

  it("can't be taken off once the order is collected: the page shows that, and the dialog says why", async () => {
    await show();
    fireEvent.click(await screen.findByRole("button", { name: "Take rider off" }));
    fill("Reason (required)", "His bike broke down", 1);
    expect(dialog().getByText(/We tell the shop and the customer, and look for another rider\.$/)).toBeTruthy();
    api.admin.unassignRider.mockImplementationOnce(async () => {
      answer = { ...ANSWER, order: { ...ORDER, status: "picked_up" }, rider_actions: { choose: false, take_off: false } };
      throw new ApiError(409, "invalid_transition", "Order has no rider to unassign before pickup");
    });
    fireEvent.click(dialog().getByRole("button", { name: "Take rider off" }));
    expect(await dialog().findByText("Order has no rider to unassign before pickup")).toBeTruthy();
    await waitFor(() => expect(screen.queryByRole("combobox", { name: "Rider" })).toBeNull()); // nobody can be chosen any more
    fireEvent.click(dialog().getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("button", { name: "Take rider off" })).toBeNull();
  });

  it("has no shop to tell when it is a package", async () => {
    answer = { ...ANSWER, order: { ...ORDER, vertical: "parcel", parcel: PARCEL } };
    await show();
    fireEvent.click(await screen.findByRole("button", { name: "Take rider off" }));
    expect(dialog().getByText(/We tell the customer, and look for another rider\.$/)).toBeTruthy();
  });

  it("is not taken off by a question about the rider before them", async () => {
    const again = await show();
    fireEvent.click(await screen.findByRole("button", { name: "Take rider off" }));
    expect(screen.getByRole("dialog", { name: "Take Chidi Okafor off?" })).toBeTruthy();
    answer = { ...ANSWER, order: { ...ORDER, rider_id: "u2", rider_name: "Tunde Ade" } }; // a colleague chose them
    await again();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(press("Take rider off")).toBeTruthy();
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
