import { ApiError, type Order, type OrderActions, type OrderStatus, type PricedLine } from "@gudmeal/api-client";
import { onlineManager, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense } from "react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

/** What the server lets a shop do in each state (`shop_actions` in domain/order_rules.py). */
const ACTIONS: Partial<Record<OrderStatus, OrderActions>> = {
  submitted_to_restaurant: { accept: true, reject: true },
  restaurant_accepted: { preparing: true, ready: true, more_time: true, cannot_fulfil: true },
  preparing: { ready: true, more_time: true, cannot_fulfil: true },
  ready_for_pickup: { cannot_fulfil: true },
  rider_assigned: { cannot_fulfil: true },
};
const line = (item_id: string, name: string, over: Partial<PricedLine> = {}): PricedLine => ({
  item_id, name, kind: "main", quantity: 1, unit_price_kobo: 350_000, options_unit_price_kobo: 0, line_total_kobo: 350_000,
  selections: [], selection_labels: [], notes: null, ...over,
});
const order = (over: Partial<Order> & { status: OrderStatus }): Order => ({
  id: `o-${over.short_code ?? "A1B2"}`, short_code: "A1B2", customer_id: "c1", customer_name: "Ada Obi", restaurant_id: "r-main",
  restaurant_name: "Ofada Hub", restaurant_address: "1 Allen Avenue", restaurant_location: { lat: 6.6018, lng: 3.3515 },
  fulfillment: "delivery", lines: [line("ofada", "Ofada rice", { quantity: 2, line_total_kobo: 700_000 })],
  breakdown: {
    subtotal_kobo: 700_000, delivery_fee_kobo: 80_000, service_fee_kobo: 30_000, small_order_fee_kobo: 0, vat_kobo: 0,
    discount_kobo: 0, total_kobo: 810_000, discount_funded_by: null, voucher_code: null,
  },
  delivery_address: null, distance_km: 2, scheduled_for: null,
  payment: { provider: "paystack", reference: "ref", status: "paid", paid_at: "2026-11-24T10:00:00Z" },
  rider_id: null, rider_name: null, prep_minutes: null, estimated_delivery_at: null, accepted_at: null, ready_at: null,
  picked_up_at: null, delivered_at: null, completed_at: null, cancelled_at: null, cancellation_reason: null, refund_total_kobo: 0,
  reviewed: false, channel: "web", created_at: "2026-11-24T10:00:00Z", updated_at: "2026-11-24T10:00:00Z",
  progress: { step: 1, total_steps: 5, label: "" }, audience: "restaurant", restaurant_earning_kobo: 595_000,
  actions: ACTIONS[over.status], ...over,
});

let board: Order[] = [];
const api = {
  partner: {
    orders: vi.fn(async () => board),
    accept: vi.fn(async (_rid: string, _oid: string, _prep: number) => ({})),
    preparing: vi.fn(async (_rid: string, _oid: string) => ({})),
    ready: vi.fn(async (_rid: string, _oid: string, _checked?: number[]) => ({})),
    moreTime: vi.fn(async (_rid: string, _oid: string, _minutes: number, _readyBy?: string | null) => ({})),
    reject: vi.fn(async (_rid: string, _oid: string, _reason: string, _soldOut?: string[]) => ({})),
    handover: vi.fn(async (_rid: string, _oid: string, _code: string) => ({})),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));

const { default: OrdersBoard } = await import("./page");

/** A promise React's `use` reads at once (as Next.js passes already-known route params), so nothing suspends. */
const known = <T,>(value: T) => Object.assign(Promise.resolve(value), { status: "fulfilled", value });

let qc: QueryClient;
function show() {
  qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <Suspense fallback={<p>Loading</p>}><OrdersBoard params={known({ rid: "r-main" })} /></Suspense>
    </QueryClientProvider>,
  );
}

beforeAll(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
});
afterEach(() => {
  cleanup();
  onlineManager.setOnline(true);
  vi.clearAllMocks();
  window.localStorage.clear();
});
const column = async (name: string) => within(await screen.findByRole("region", { name }));

describe("the order board (ADR-0028)", () => {
  it("shows that a split payment is in, and the kitchen confirms the order", async () => {
    board = [order({
      status: "submitted_to_restaurant", short_code: "K7Q2",
      payment: { provider: "paystack", reference: "ref", status: "paid", paid_at: "2026-11-24T10:00:00Z", split_to_business_kobo: 595_000 },
    })];
    show();
    const card = within(await screen.findByRole("region", { name: "New" }));
    expect(card.getByText("Payment received")).toBeTruthy();
    expect(card.getByText(/sent to your bank account by Paystack/)).toBeTruthy();
    fireEvent.click(card.getByRole("button", { name: "Confirm order" }));
    await waitFor(() => expect(api.partner.accept).toHaveBeenCalledWith("r-main", "o-K7Q2", 20));
  });

  it("says that the payment is in, and where the money goes, when an order arrives", async () => {
    board = [];
    show();
    await screen.findByText("No active orders");
    board = [order({
      status: "submitted_to_restaurant", short_code: "K7Q2",
      payment: { provider: "paystack", reference: "ref", status: "paid", paid_at: "2026-11-24T10:00:00Z", split_to_business_kobo: 595_000 },
    })];
    await qc.invalidateQueries({ queryKey: ["orders", "r-main"] });
    await waitFor(() => expect(screen.getByRole("status").textContent)
      .toBe("Payment received for #K7Q2: ₦5,950 is on its way to your bank account (Paystack). Confirm the order to start."));

    board = [...board, order({ status: "submitted_to_restaurant", short_code: "W3KL" })];
    await qc.invalidateQueries({ queryKey: ["orders", "r-main"] });
    await waitFor(() => expect(screen.getByRole("status").textContent).toBe("Payment received for #W3KL. Confirm the order to start."));
  });

  it("says when a scheduled order is wanted", async () => {
    board = [order({ status: "submitted_to_restaurant", scheduled_for: "2099-12-25T12:00:00Z" })]; // never today
    show();
    const card = within(await screen.findByRole("region", { name: "New" }));
    expect(card.getByText(/^For 25 Dec,? 1:00 pm$/i)).toBeTruthy();
  });

  it("marks a paid order whose share comes in the weekly payout", async () => {
    board = [order({ status: "submitted_to_restaurant" })];
    show();
    const card = within(await screen.findByRole("region", { name: "New" }));
    expect(card.getByText("Payment received")).toBeTruthy();
    expect(card.getByText(/in your weekly payout/)).toBeTruthy();
    expect(card.queryByText(/sent to your bank account/)).toBeNull();
    expect(document.body.textContent).not.toMatch(/wallet|pay on delivery|cash on delivery/i);
  });

  it("shows the rider coming with their number and minutes away, then who picked the order up", async () => {
    board = [
      order({
        status: "rider_assigned", short_code: "R1D3", rider_id: "rider-1", rider_name: "Musa", ready_at: "2026-11-24T10:20:00Z",
        rider: { name: "Musa Bello", phone: "+2348011112222", eta_minutes: 6, verified: true },
      }),
      order({
        status: "picked_up", short_code: "P1CK", rider_id: "rider-2", rider_name: "Tunde",
        rider: { name: "Tunde Ade", phone: "+2348033334444", eta_minutes: null, verified: false },
      }),
    ];
    show();
    const waiting = within(await screen.findByRole("region", { name: "Ready / awaiting rider" }));
    expect(waiting.getByText("Musa Bello")).toBeTruthy();
    expect(waiting.getByText("Verified")).toBeTruthy();
    expect(waiting.getByRole("link", { name: "+2348011112222" }).getAttribute("href")).toBe("tel:+2348011112222");
    expect(waiting.getByText("Arrives in about 6 min")).toBeTruthy();

    const gone = within(screen.getByRole("region", { name: "Picked up" }));
    expect(gone.getByText(/Picked up by/)).toBeTruthy();
    expect(gone.getByText("Tunde Ade")).toBeTruthy();
    expect(gone.queryByText(/Arrives in/)).toBeNull();
  });
});

describe("reliable orders (ADR-0040)", () => {
  it("counts the time to answer down from the server's seconds, also on a computer whose clock is wrong", async () => {
    vi.useFakeTimers({ now: new Date("2031-01-01T00:00:00Z") });
    const pass = (seconds: number) => act(async () => { await vi.advanceTimersByTimeAsync(seconds * 1000); });
    try {
      board = [order({ status: "submitted_to_restaurant", accept_by: "2026-12-25T13:09:56Z", accept_seconds_left: 479 })];
      show();
      await pass(0.01);
      expect(screen.getByRole("timer").textContent).toBe("7 min 59 s left to answer");
      await pass(10);
      expect(screen.getByRole("timer").textContent).toBe("7 min 49 s left to answer");
      await pass(425);
      expect(screen.getByRole("timer").textContent).toBe("44 s left to answer");
      await pass(60);
      expect(screen.getByRole("timer").textContent).toBe("Time is up. Answer now, before the order is cancelled.");
      expect(screen.getByRole("button", { name: "Confirm order" })).toHaveProperty("disabled", false); // the server decides
    } finally {
      vi.useRealTimers();
    }
  });

  it("puts what is most pressing first, and keeps an order that is still cooking in Preparing when its rider is known", async () => {
    board = [
      order({ status: "submitted_to_restaurant", short_code: "NEW2", accept_by: "2026-12-25T13:09:00Z" }),
      order({ status: "submitted_to_restaurant", short_code: "NEW1", accept_by: "2026-12-25T13:04:00.5Z" }),
      order({ status: "preparing", short_code: "COOK2", ready_by: "2026-12-25T13:40:00+00:00" }),
      order({ status: "rider_assigned", short_code: "COOK1", ready_by: "2026-12-25T13:20:00+00:00", actions: { ready: true, more_time: true, cannot_fulfil: true } }),
      order({ status: "rider_assigned", short_code: "DONE1", ready_at: "2026-12-25T13:10:00Z" }),
    ];
    show();
    const codes = async (name: string) => (await column(name)).queryAllByText(/^#/).map((e) => e.textContent);
    expect(await codes("New")).toEqual(["#NEW1", "#NEW2"]);
    expect(await codes("Preparing")).toEqual(["#COOK1", "#COOK2"]);
    expect(await codes("Ready / awaiting rider")).toEqual(["#DONE1"]);
  });

  it("shows when an order should be ready, and that it is late when the server says so", async () => {
    const at = (minutes: number) => new Date(Date.now() + minutes * 60_000).toISOString();
    board = [
      order({ status: "preparing", short_code: "FINE", ready_by: at(11.5) }),
      order({ status: "preparing", short_code: "LATE", ready_by: at(-3.5), late: true }),
      // This computer's clock runs ahead of the server's, or behind it: no minutes that contradict what the server says.
      order({ status: "preparing", short_code: "AHEAD", ready_by: at(-30), late: false }),
      order({ status: "preparing", short_code: "BEHIND", ready_by: at(30), late: true }),
    ];
    show();
    const card = async (code: string) => (await screen.findByText(`#${code}`)).closest<HTMLElement>("[class*=shadow-card]")!;
    expect((await card("FINE")).textContent).toMatch(/Ready by \d+:\d\d [AP]M · 12 min left/);
    expect(within(await card("FINE")).queryByText("Late")).toBeNull();
    expect((await card("LATE")).textContent).toMatch(/Ready by \d+:\d\d [AP]M · 4 min late/);
    expect(within(await card("LATE")).getByText("Late")).toBeTruthy();
    expect((await card("AHEAD")).textContent).toMatch(/Ready by \d+:\d\d [AP]M/);
    expect((await card("AHEAD")).textContent).not.toMatch(/min left|min late|Late/);
    expect(within(await card("BEHIND")).getByText("Late")).toBeTruthy();
    expect((await card("BEHIND")).textContent).not.toMatch(/min left/);
  });

  it("puts an allergy in a box of its own", async () => {
    board = [order({ status: "submitted_to_restaurant", allergy_notes: ["peanuts", "crayfish"] })];
    show();
    expect((await column("New")).getByText("Allergy: peanuts · crayfish")).toBeTruthy();
  });

  it("marks an order ready with the items that were ticked, and asks when some are not", async () => {
    board = [order({ status: "preparing", lines: [line("ofada", "Ofada rice", { quantity: 2 }), line("dodo", "Dodo", { notes: "well done" })] })];
    show();
    const card = await column("Preparing");
    fireEvent.click(card.getByRole("checkbox", { name: /Ofada rice/ }));
    fireEvent.click(card.getByRole("button", { name: "Mark ready" }));
    const box = within(screen.getByRole("dialog"));
    expect(box.getByText("Not everything is ticked")).toBeTruthy();
    expect(box.getAllByRole("listitem").map((li) => li.textContent)).toEqual(["1× Dodo"]);
    fireEvent.click(box.getByRole("button", { name: "Go back" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(api.partner.ready).not.toHaveBeenCalled();

    // What was ticked is still there after a look at another page.
    cleanup();
    show();
    const again = await column("Preparing");
    expect(again.getByRole("checkbox", { name: /Ofada rice/ })).toHaveProperty("checked", true);
    fireEvent.click(again.getByRole("button", { name: "Mark ready" }));
    fireEvent.click(screen.getByRole("button", { name: "It is all in, mark ready" }));
    await waitFor(() => expect(api.partner.ready).toHaveBeenLastCalledWith("r-main", "o-A1B2", [0]));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());

    fireEvent.click(again.getByRole("checkbox", { name: /Dodo/ }));
    await waitFor(() => expect(again.getByRole("button", { name: "Mark ready" })).toHaveProperty("disabled", false));
    fireEvent.click(again.getByRole("button", { name: "Mark ready" }));
    await waitFor(() => expect(api.partner.ready).toHaveBeenLastCalledWith("r-main", "o-A1B2", [0, 1])); // nothing to ask
  });

  it("asks for more time, and shows why the server says no", async () => {
    board = [order({ status: "preparing", rider_id: "rider-1", ready_by: "2026-12-25T13:40:00+00:00" })];
    show();
    fireEvent.click((await column("Preparing")).getByRole("button", { name: "Need more time" }));
    const box = within(screen.getByRole("dialog"));
    expect(box.getAllByRole("button").map((b) => b.textContent)).toEqual(["✕", "5 minutes", "10 minutes", "15 minutes", "20 minutes", "30 minutes"]);
    expect(box.getByText(/We tell the customer and the rider the new time/)).toBeTruthy();
    const no = "You can add at most 60 minutes. If it takes longer, tell the customer that you can't fulfil the order.";
    api.partner.moreTime.mockRejectedValueOnce(new ApiError(422, "validation_failed", no));
    fireEvent.click(box.getByRole("button", { name: "30 minutes" }));
    expect((await box.findByRole("alert")).textContent).toBe(no);
    fireEvent.click(box.getByRole("button", { name: "15 minutes" }));
    await waitFor(() => expect(api.partner.moreTime).toHaveBeenLastCalledWith("r-main", "o-A1B2", 15, "2026-12-25T13:40:00+00:00"));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("adds the time once, also when the answer to the first press got lost", async () => {
    const before = "2026-12-25T13:40:00+00:00";
    board = [order({ status: "preparing", ready_by: before })];
    show();
    fireEvent.click((await column("Preparing")).getByRole("button", { name: "Need more time" }));
    api.partner.moreTime.mockImplementationOnce(async () => {
      board = [order({ status: "preparing", ready_by: "2026-12-25T13:55:00+00:00" })];
      throw new ApiError(0, "network_error", "We couldn't reach Yummy Chops.");
    });
    fireEvent.click(screen.getByRole("button", { name: "15 minutes" }));
    expect(await screen.findByText("We couldn't reach Yummy Chops.")).toBeTruthy();
    void qc.refetchQueries({ queryKey: ["orders", "r-main"] }); // as the bell does every few seconds
    expect(await screen.findByText(/Ready by 2:55 PM/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "15 minutes" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    // The time it was about, so that the server sees that it has these minutes already.
    expect(api.partner.moreTime.mock.calls).toEqual([["r-main", "o-A1B2", 15, before], ["r-main", "o-A1B2", 15, before]]);
  });

  it("says that an order can't be fulfilled, and switches off what is sold out", async () => {
    // The same dish twice, with other choices: it is sold out once.
    board = [order({ status: "preparing", accepted_at: "2026-12-25T13:01:56Z", lines: [line("ofada", "Ofada rice"), line("ofada", "Ofada rice", { selection_labels: ["Protein: Beef"] }), line("dodo", "Dodo")] })];
    show();
    const menu = vi.spyOn(qc, "invalidateQueries");
    fireEvent.click((await column("Preparing")).getByRole("button", { name: "Can't fulfil this order" }));
    const box = within(screen.getByRole("dialog"));
    expect(box.getByText("The customer gets all the money back.")).toBeTruthy();
    expect(box.getByText("What you tick is switched off on your menu, so nobody else can order it.")).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/ranking/i); // nothing happens to it (the old text said so)
    expect(box.getByRole("button", { name: "Cancel and refund" })).toHaveProperty("disabled", true); // no reason yet
    expect(box.getAllByRole("checkbox")).toHaveLength(2);
    fireEvent.click(box.getByRole("checkbox", { name: "Ofada rice" }));
    expect(box.getByLabelText<HTMLTextAreaElement>("Why?").value).toBe("Ofada rice is sold out");
    fireEvent.click(box.getByRole("checkbox", { name: "Dodo" }));
    expect(box.getByLabelText<HTMLTextAreaElement>("Why?").value).toBe("Ofada rice and Dodo are sold out");
    fireEvent.click(box.getByRole("button", { name: "Cancel and refund" }));
    await waitFor(() => expect(api.partner.reject).toHaveBeenCalledWith("r-main", "o-A1B2", "Ofada rice and Dodo are sold out", ["ofada", "dodo"]));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(menu).toHaveBeenCalledWith({ queryKey: ["menu", "r-main"] });
  });

  it("rejects a new order with the shop's own words, in the words of a shop", async () => {
    board = [order({ status: "submitted_to_restaurant", vertical: "market", lines: [line("beans", "Beans, 1 derica")] })];
    show();
    fireEvent.click((await column("New")).getByRole("button", { name: "Reject" }));
    const box = within(screen.getByRole("dialog"));
    expect(box.getByText("Out of stock?")).toBeTruthy();
    expect(box.getByText(/switched off on your product list/)).toBeTruthy();
    fireEvent.change(box.getByLabelText("Why?"), { target: { value: "We have no power " } });
    fireEvent.click(box.getByRole("checkbox", { name: "Beans, 1 derica" })); // what was typed stays
    fireEvent.click(box.getByRole("button", { name: "Reject and refund" }));
    await waitFor(() => expect(api.partner.reject).toHaveBeenCalledWith("r-main", "o-A1B2", "We have no power", ["beans"]));
  });

  it("gives a short reason when the names of all that is sold out are too long for the server", async () => {
    const lines = Array.from({ length: 9 }, (_, i) => line(`i${i}`, `Family platter with everything on it, size ${i}`));
    board = [order({ status: "submitted_to_restaurant", lines })];
    show();
    fireEvent.click((await column("New")).getByRole("button", { name: "Reject" }));
    const box = within(screen.getByRole("dialog"));
    const why = box.getByLabelText<HTMLTextAreaElement>("Why?");
    const [first, ...others] = box.getAllByRole("checkbox");
    fireEvent.click(first!);
    expect(why.value).toBe("Family platter with everything on it, size 0 is sold out");
    others.forEach((box) => fireEvent.click(box));
    expect(why.value).toBe("9 items are sold out");
  });

  it("offers only what the server allows, and nothing when it does not say", async () => {
    board = [
      order({ status: "rider_assigned", short_code: "WAIT", ready_at: "2026-12-25T13:10:00Z" }),
      order({ status: "preparing", short_code: "OLD", actions: undefined, ready_by: undefined, allergy_notes: undefined }),
      order({ status: "ready_for_pickup", short_code: "SHOP", fulfillment: "pickup", actions: { cannot_fulfil: true, handover: true } }),
    ];
    show();
    const waiting = await column("Ready / awaiting rider");
    expect(waiting.getAllByRole("button").map((b) => b.textContent)).toEqual(["Can't fulfil this order", "Can't fulfil this order", "Hand over"]);
    expect((await column("Preparing")).queryAllByRole("button")).toEqual([]);
    fireEvent.change(screen.getByLabelText("Customer pickup code"), { target: { value: "1234" } });
    fireEvent.click(screen.getByRole("button", { name: "Hand over" }));
    await waitFor(() => expect(api.partner.handover).toHaveBeenCalledWith("r-main", "o-SHOP", "1234"));
  });

  it("says that the rider is here, which code to read to them, and what was packed", async () => {
    board = [order({
      status: "rider_assigned", rider_id: "rider-1", rider_name: "Chidi Okafor", ready_at: "2026-12-25T13:15:00Z", arrived_at_shop_at: "2026-12-25T13:20:00Z",
      pickup_code: "1184", checked_lines: [0], lines: [line("ofada", "Ofada rice"), line("dodo", "Dodo")],
      rider: { name: "Chidi Okafor", phone: "+2348000000200", eta_minutes: 1, verified: false },
    })];
    show();
    const card = await column("Ready / awaiting rider");
    expect(card.getByText(/Rider is here, since 2:20 PM/)).toBeTruthy();
    expect(card.queryByText(/Arrives in/)).toBeNull();
    expect(card.getByText("Read this code to the rider").nextElementSibling!.textContent).toBe("1184");
    expect(card.getByText("Marked ready at 2:15 PM")).toBeTruthy();
    const packed = card.getAllByRole("listitem").map((li) => within(li).queryByRole("img", { name: "Checked" }) !== null);
    expect(packed).toEqual([true, false]);
  });

  it("sends a step once, however often it is pressed, and stays busy until the board shows the result", async () => {
    board = [order({ status: "submitted_to_restaurant" })];
    show();
    const confirm = (await column("New")).getByRole("button", { name: "Confirm order" });
    let fresh!: (orders: Order[]) => void;
    api.partner.orders.mockImplementationOnce(() => new Promise<Order[]>((done) => { fresh = done; }));
    fireEvent.click(confirm);
    fireEvent.click(confirm); // before the page could switch it off
    await waitFor(() => expect(confirm).toHaveProperty("disabled", true));
    await waitFor(() => expect(api.partner.orders).toHaveBeenCalledTimes(2));
    expect(confirm).toHaveProperty("disabled", true); // accepted, but the board does not show it yet
    expect(screen.getByRole("button", { name: "Reject" })).toHaveProperty("disabled", true);
    fresh([order({ status: "restaurant_accepted", accepted_at: "2026-12-25T13:01:56Z" })]);
    fireEvent.click(await screen.findByRole("button", { name: "Start preparing" }));
    await waitFor(() => expect(api.partner.preparing).toHaveBeenCalledTimes(1));
    expect(api.partner.accept).toHaveBeenCalledTimes(1);
  });

  it("shows why a step did not work, and does not send minutes the server refuses", async () => {
    board = [order({ status: "submitted_to_restaurant" })];
    show();
    const card = await column("New");
    fireEvent.change(card.getByRole("spinbutton"), { target: { value: "" } });
    expect(card.getByRole("button", { name: "Confirm order" })).toHaveProperty("disabled", true);
    fireEvent.change(card.getByRole("spinbutton"), { target: { value: "25" } });
    api.partner.accept.mockRejectedValueOnce(new ApiError(409, "invalid_transition", "The customer has cancelled this order"));
    fireEvent.click(card.getByRole("button", { name: "Confirm order" }));
    expect((await card.findByRole("alert")).textContent).toBe("The customer has cancelled this order");
    expect(api.partner.accept).toHaveBeenCalledWith("r-main", "o-A1B2", 25);
    fireEvent.click(card.getByRole("button", { name: "Confirm order" }));
    await waitFor(() => expect(api.partner.accept).toHaveBeenCalledTimes(2));
  });

  it("says at once that there is no connection, and sends nothing later by itself", async () => {
    board = [order({ status: "submitted_to_restaurant" })];
    show();
    const confirm = (await column("New")).getByRole("button", { name: "Confirm order" });
    onlineManager.setOnline(false); // the browser knows it
    api.partner.accept.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    fireEvent.click(confirm);
    expect(await screen.findByText("We couldn't reach Yummy Chops.")).toBeTruthy();
    expect(confirm).toHaveProperty("disabled", false);
    onlineManager.setOnline(true);
    await act(async () => { await new Promise((later) => setTimeout(later, 20)); });
    expect(api.partner.accept).toHaveBeenCalledTimes(1);
  });

  it("keeps the orders on the screen while the connection is gone, and can try again when there are none yet", async () => {
    api.partner.orders.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    board = [order({ status: "preparing" })];
    show();
    expect(await screen.findByText("We couldn't reach Yummy Chops.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("#A1B2")).toBeTruthy();
    api.partner.orders.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    void qc.invalidateQueries({ queryKey: ["orders", "r-main"] });
    await waitFor(() => expect(qc.getQueryState(["orders", "r-main"])?.status).toBe("error"));
    await act(async () => { await new Promise((later) => setTimeout(later, 20)); }); // the page has heard of it
    expect(screen.getByText("#A1B2")).toBeTruthy();
    expect(screen.queryByText("We couldn't reach Yummy Chops.")).toBeNull(); // the bell says so, on every page
  });
});
