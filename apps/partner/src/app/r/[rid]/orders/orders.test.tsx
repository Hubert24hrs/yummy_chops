import { ApiError, type MenuItem, type OptionGroup, type Order, type OrderActions, type OrderChange, type OrderStatus, type PricedLine, type SoldOutReport } from "@gudmeal/api-client";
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

const split = (split_to_business_kobo: number): Order["payment"] => ({ provider: "paystack", reference: "ref", status: "paid", paid_at: "2026-11-24T10:00:00Z", split_to_business_kobo });

const item = (id: string, name: string, price_kobo: number, over: Partial<MenuItem> = {}): MenuItem => ({
  id, restaurant_id: "r-main", category_id: "c-rice", name, description: "", price_kobo, image_url: null, kind: "main", tags: [], dietary: [],
  allergens: [], serves: 1, spice_level: 0, is_available: true, is_active: true, popularity: 0, option_group_ids: [], prep_minutes: null, position: 0, ...over,
});
const PROTEIN: OptionGroup = {
  id: "g-protein", restaurant_id: "r-main", name: "Choose your protein", min_select: 1, max_select: 1, choices: [
    { id: "chicken", name: "Fried chicken", price_delta_kobo: 0, is_available: false },
    { id: "beef", name: "Beef", price_delta_kobo: 0, is_available: true },
    { id: "goat", name: "Goat meat", price_delta_kobo: 80_000, is_available: true },
  ],
};
const MENU = {
  items: [
    item("moimoi", "Moi Moi", 150_000, { category_id: "c-sides" }),
    item("jollof", "Party Jollof Rice", 550_000, { option_group_ids: ["g-protein"] }),
    item("chapman", "Chapman", 250_000, { category_id: "c-drinks" }),
    item("zobo", "Zobo", 300_000, { category_id: "c-drinks", unit_label: "50 cl" }),
    item("malt", "Malt drink", 100_000, { category_id: "c-drinks", is_available: false }),
  ],
  option_groups: [PROTEIN], categories: [], restaurant: {},
};

let board: Order[] = [];
const api = {
  orders: { get: vi.fn(async (_id: string): Promise<Order> => { throw new ApiError(404, "not_found", "Order not found"); }) },
  partner: {
    menu: vi.fn(async (_rid: string) => MENU),
    reportSoldOut: vi.fn(async (_rid: string, _oid: string, _report: SoldOutReport) => ({})),
    withdrawSoldOut: vi.fn(async (_rid: string, _oid: string, _change: string) => ({})),
    orders: vi.fn(async () => board),
    restaurants: vi.fn(async () => [{ role: "staff", restaurant: { id: "r-lekki", avg_prep_minutes: 50 } }, { role: "staff", restaurant: { id: "r-main", avg_prep_minutes: 35 } }]),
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
/** `opened`: the order in the address, when a notice led here. */
function show(opened?: string) {
  qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <Suspense fallback={<p>Loading</p>}><OrdersBoard params={known({ rid: "r-main" })} searchParams={known({ order: opened })} /></Suspense>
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
    expect(card.getByText(/^Your earning/).textContent).toBe("Your earning: ₦5,950 · Paystack sends it to your bank account");
    // It starts with the time that this shop usually needs, as its settings have it.
    await waitFor(() => expect(card.getByRole("spinbutton")).toHaveProperty("value", "35"));
    fireEvent.click(card.getByRole("button", { name: "Confirm order" }));
    await waitFor(() => expect(api.partner.accept).toHaveBeenCalledWith("r-main", "o-K7Q2", 35));
  });

  it("does not wait for the shop's usual time, and does not change what was typed when it comes", async () => {
    let answer!: () => void;
    api.partner.restaurants.mockImplementationOnce(() => new Promise((done) => { answer = () => done([{ role: "staff", restaurant: { id: "r-main", avg_prep_minutes: 35 } }]); }));
    board = [order({ status: "submitted_to_restaurant", short_code: "ONE" }), order({ status: "submitted_to_restaurant", short_code: "TWO" })];
    show();
    const [one, two] = (await column("New")).getAllByRole<HTMLInputElement>("spinbutton");
    expect([one!.value, two!.value]).toEqual(["20", "20"]);
    fireEvent.change(one!, { target: { value: "45" } });
    await act(async () => answer());
    await waitFor(() => expect(two!.value).toBe("35"));
    expect(one!.value).toBe("45");
  });

  it("says on which day an order was made that is not from today", async () => {
    board = [order({ status: "submitted_to_restaurant", created_at: "2026-11-24T10:00:00Z", scheduled_for: "2099-12-25T12:00:00Z" })];
    show();
    expect((await column("New")).getByText("24 Nov, 11:00 AM · Ada Obi")).toBeTruthy();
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
      .toBe("Payment received for #K7Q2: Paystack sends ₦5,950 to your bank account. Confirm the order to start."));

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
    expect(card.queryByText(/to your bank account/)).toBeNull();
    expect(document.body.textContent).not.toMatch(/wallet|pay on delivery|cash on delivery/i);
  });

  it("says what we take back when Paystack sends more than the shop earns, because something came off the order", async () => {
    board = [order({ status: "preparing", restaurant_earning_kobo: 1_190_000, payment: split(1_360_000) })];
    show();
    expect((await screen.findByText(/^Your earning/)).textContent)
      .toBe("Your earning: ₦11,900. Paystack sends ₦13,600 to your bank account, and we take the ₦1,700 too much off what you earn next.");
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
    const waiting = within(await screen.findByRole("region", { name: "Ready / awaiting rider or customer" }));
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
    expect(await codes("Ready / awaiting rider or customer")).toEqual(["#DONE1"]);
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
    const waiting = await column("Ready / awaiting rider or customer");
    expect(waiting.getAllByRole("button").map((b) => b.textContent)).toEqual(["Can't fulfil this order", "Can't fulfil this order", "Hand over"]);
    expect((await column("Preparing")).queryAllByRole("button")).toEqual([]);
    fireEvent.change(screen.getByLabelText("Customer pickup code"), { target: { value: "1234" } });
    fireEvent.click(screen.getByRole("button", { name: "Hand over" }));
    await waitFor(() => expect(api.partner.handover).toHaveBeenCalledWith("r-main", "o-SHOP", "1234"));
  });

  it("says at the field that a code is wrong, and whom to ask", async () => {
    board = [order({ status: "ready_for_pickup", short_code: "SHOP", fulfillment: "pickup", actions: { cannot_fulfil: true, handover: true } })];
    show();
    const field = await screen.findByLabelText("Customer pickup code");
    fireEvent.change(field, { target: { value: "1243" } });
    api.partner.handover.mockRejectedValueOnce(new ApiError(422, "incorrect_code", "This is not the pickup code. Ask the customer to read it out again."));
    fireEvent.click(screen.getByRole("button", { name: "Hand over" }));
    const said = await screen.findByRole("alert"); // once
    expect(said.textContent).toBe("This is not the pickup code. Ask the customer to read it out again.");
    expect(field.getAttribute("aria-describedby")).toBe(said.id);
    expect(field.closest("form")!.contains(said)).toBe(true);
  });

  it("says that the rider is here, which code to read to them, and what was packed", async () => {
    board = [order({
      status: "rider_assigned", rider_id: "rider-1", rider_name: "Chidi Okafor", ready_at: "2026-12-25T13:15:00Z", arrived_at_shop_at: "2026-12-25T13:20:00Z",
      pickup_code: "1184", checked_lines: [0], lines: [line("ofada", "Ofada rice"), line("dodo", "Dodo")],
      rider: { name: "Chidi Okafor", phone: "+2348000000200", eta_minutes: 1, verified: false },
    })];
    show();
    const card = await column("Ready / awaiting rider or customer");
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

describe("the note about a payment", () => {
  it("goes away once the order is confirmed, and comes back for the next one", async () => {
    board = [];
    show();
    await screen.findByText("No active orders");
    const again = () => qc.invalidateQueries({ queryKey: ["orders", "r-main"] });
    board = [order({ status: "submitted_to_restaurant", short_code: "K7Q2" })];
    await again();
    await waitFor(() => expect(screen.getByRole("status").textContent).toBe("Payment received for #K7Q2. Confirm the order to start."));
    api.partner.accept.mockImplementationOnce(async () => {
      board = [order({ status: "restaurant_accepted", short_code: "K7Q2" })];
      return {};
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm order" }));
    expect(await (await column("Preparing")).findByText("#K7Q2")).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe("");

    board = [...board, order({ status: "submitted_to_restaurant", short_code: "W3KL" })];
    await again();
    await waitFor(() => expect(screen.getByRole("status").textContent).toBe("Payment received for #W3KL. Confirm the order to start."));
    board = [board[0]!]; // the customer cancelled it before anybody answered
    await again();
    await waitFor(() => expect(screen.getByRole("status").textContent).toBe(""));
  });
});

describe("the order that a notice is about", () => {
  it("is shown among the others while it is on the board", async () => {
    board = [order({ status: "preparing", short_code: "ONE" }), order({ status: "preparing", short_code: "TWO" })];
    show("o-TWO");
    const card = (await screen.findByText("#TWO")).closest<HTMLElement>("[tabindex='-1']")!;
    await waitFor(() => expect(document.activeElement).toBe(card));
    expect(api.orders.get).not.toHaveBeenCalled();
  });

  it("is looked up when it is over", async () => {
    board = [];
    api.orders.get.mockResolvedValueOnce(order({
      status: "cancelled", short_code: "OVER", actions: {}, cancelled_at: "2026-12-25T13:10:00Z",
      cancellation: { by: "customer", text: "The customer cancelled this order." },
    }));
    show("o-OVER");
    const box = within(await screen.findByRole("region", { name: "The order you opened" }));
    expect(await box.findByText("#OVER")).toBeTruthy();
    expect(box.getByText("The customer cancelled this order.")).toBeTruthy();
    expect(box.queryByText(/Your earning/)).toBeNull(); // there is none
    expect(box.queryAllByRole("button")).toEqual([]);
    expect(box.getByRole("link", { name: "Close" }).getAttribute("href")).toBe("/r/r-main/orders");
  });

  it.each<[OrderStatus, string]>([
    ["refund_pending", "Refund pending"], ["partially_refunded", "Partially refunded"], ["refunded", "Refunded"], ["disputed", "Under review"],
  ])("promises no money for it when it is %s", async (status, label) => {
    board = [];
    // Finished first: the server has no words of a cancellation for it, and its earning is the one from before the refund.
    api.orders.get.mockResolvedValueOnce(order({ status, short_code: "BACK", actions: {}, completed_at: "2026-12-25T13:10:00Z", cancellation: null }));
    show("o-BACK");
    const box = within(await screen.findByRole("region", { name: "The order you opened" }));
    expect(await box.findByText(label)).toBeTruthy();
    expect(box.queryByText(/Your earning|payout|Payment received/)).toBeNull();
  });

  const goesBack = "Paystack sends ₦13,600 for this order to your bank account. The customer gets their money back, so we take it off what you earn next.";
  it.each<[string, Partial<Order>, string | null]>([
    ["the shop could not take it", { cancellation: { by: "shop", text: "You could not fulfil this order: Chapman is sold out." } }, goesBack],
    ["the customer called it off early", { cancellation: { by: "customer", text: "The customer cancelled this order." }, accepted_at: "2026-12-25T13:01:00Z" }, goesBack],
    ["its money comes in the weekly payout", { cancellation: { by: "shop", text: "You could not fulfil this order." }, payment: split(0) }, null],
    // The shop is paid for these all the same, or our team decides whether it is.
    ["it was ready", { cancellation: { by: "customer", text: "The customer cancelled this order." }, accepted_at: "2026-12-25T13:01:00Z", ready_at: "2026-12-25T13:20:00Z" }, null],
    ["our team ended it", { cancellation: { by: "team", text: "Our team cancelled this order." }, accepted_at: "2026-12-25T13:01:00Z" }, null],
  ])("says whether the money for one that was called off goes back: %s", async (_why, over, said) => {
    board = [];
    api.orders.get.mockResolvedValueOnce(order({ status: "refunded", short_code: "BACK", actions: {}, payment: split(1_360_000), ...over }));
    show("o-BACK");
    const box = within(await screen.findByRole("region", { name: "The order you opened" }));
    expect(await box.findByText(over.cancellation!.text)).toBeTruthy();
    expect(box.queryByText(/Paystack/)?.textContent ?? null).toBe(said);
    expect(box.queryByText(/Your earning/)).toBeNull();
  });

  it("says what the shop earns on a finished one, but not on one of the reader's own, which comes without it", async () => {
    board = [];
    api.orders.get.mockResolvedValueOnce(order({ status: "completed", short_code: "DONE", actions: {} }));
    show("o-DONE");
    expect((await screen.findByText(/Your earning/)).textContent).toBe("Your earning: ₦5,950 · in your weekly payout");
    cleanup();
    api.orders.get.mockResolvedValueOnce(order({ status: "completed", short_code: "MINE", actions: {}, restaurant_earning_kobo: undefined }));
    show("o-MINE");
    expect(await screen.findByText("#MINE")).toBeTruthy();
    expect(screen.queryByText(/Your earning/)).toBeNull();
  });

  it("is opened at its own branch, where it can be worked on", async () => {
    board = [];
    api.partner.restaurants.mockResolvedValueOnce([
      { role: "owner", restaurant: { id: "r-main", avg_prep_minutes: 35 } },
      { role: "owner", restaurant: { id: "r-lekki", name: "Ofada Hub", branch_name: "Lekki", area: "Lekki Phase 1", avg_prep_minutes: 50 } as never },
    ]);
    api.orders.get.mockResolvedValueOnce(order({ status: "preparing", short_code: "LEKKI", restaurant_id: "r-lekki" }));
    show("o-LEKKI");
    const box = within(await screen.findByRole("region", { name: "The order you opened" }));
    expect((await box.findByRole("link", { name: "See it there" })).getAttribute("href")).toBe("/r/r-lekki/orders?order=o-LEKKI");
    expect(box.getByText(/^Order #LEKKI is at Ofada Hub, Lekki/)).toBeTruthy();
    expect(box.queryAllByRole("button")).toEqual([]); // they would ask this shop for an order that it does not have
  });

  it("says why it can't be shown, and can try again", async () => {
    board = [];
    show("o-GONE");
    expect(await screen.findByText("Order not found")).toBeTruthy();
    api.orders.get.mockResolvedValueOnce(order({ status: "completed", short_code: "GONE", actions: {} }));
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("#GONE")).toBeTruthy();
  });
});

describe("something is sold out (ADR-0046)", () => {
  const CAN: OrderActions = { preparing: true, ready: true, more_time: true, change_items: true, cannot_fulfil: true };
  const JOLLOF = line("jollof", "Party Jollof Rice", {
    quantity: 2, selections: [{ group_id: "g-protein", choice_ids: ["chicken"] }], selection_labels: ["Choose your protein: Fried chicken"],
  });
  const CHAPMAN = line("chapman", "Chapman", { quantity: 2, unit_price_kobo: 250_000, line_total_kobo: 500_000 });
  const taken = (over: Partial<Order> = {}) => order({ status: "restaurant_accepted", actions: CAN, lines: [JOLLOF, CHAPMAN], if_unavailable: "ask", ...over });
  const change = (over: Partial<OrderChange> = {}): OrderChange => ({
    id: "till-3-0001", item_id: "chapman", name: "Chapman", options: [], quantity: 2, replacement: null, allergies: [], note: null, state: "waiting",
    asked_at: new Date(Date.now() - 60_000).toISOString(), answer_by: new Date(Date.now() + 420_000).toISOString(), answered_at: null, answered_by: null,
    refund_kobo: 0, text: "The customer can choose until 6:03 PM what to do about 2 × Chapman.", line: 1, ...over,
  });
  /** The dialog, with Chapman picked. */
  async function chapmanIsOut() {
    fireEvent.click(await screen.findByRole("button", { name: "Something is sold out" }));
    const box = within(screen.getByRole("dialog", { name: "Something is sold out in #A1B2" }));
    fireEvent.click(box.getByRole("radio", { name: /^2× Chapman/ }));
    return box;
  }
  const sent = (call = 0) => api.partner.reportSoldOut.mock.calls[call]![2];

  it("asks the customer, and offers something else from the menu", async () => {
    board = [taken()];
    show();
    const menu = vi.spyOn(qc, "invalidateQueries");
    fireEvent.click(await screen.findByRole("button", { name: "Something is sold out" }));
    const box = within(screen.getByRole("dialog", { name: "Something is sold out in #A1B2" }));
    expect(box.getByRole("button", { name: "Ask the customer" })).toHaveProperty("disabled", true); // which thing?
    fireEvent.click(box.getByRole("radio", { name: /^2× Chapman/ }));
    // First what is on the same shelf; not the missing thing itself, nor what is sold out too.
    await box.findByRole("radio", { name: /Zobo/ });
    const offered = box.getAllByRole("radio").slice(2).map((r) => r.closest("label")!.textContent);
    expect(offered).toEqual(["No, nothing else", "Zobo50 cl₦3,000", "Moi Moi₦1,500", "Party Jollof Rice₦5,500"]);

    fireEvent.change(box.getByRole("searchbox", { name: "Search your menu" }), { target: { value: "moi" } });
    expect(box.queryByRole("radio", { name: /Zobo/ })).toBeNull();
    fireEvent.click(box.getByRole("radio", { name: /Moi Moi/ }));
    fireEvent.change(box.getByRole("combobox", { name: "How many are missing?" }), { target: { value: "1" } });
    fireEvent.change(box.getByRole("textbox", { name: "A note for the customer (optional)" }), { target: { value: " The mix is finished " } });
    expect(box.getByRole("checkbox", { name: "Take it off the menu too" })).toHaveProperty("checked", true);
    api.partner.reportSoldOut.mockImplementationOnce(async () => { board = [taken({ actions: { ...CAN, ready: false }, changes: [change()] })]; return {}; });
    fireEvent.click(box.getByRole("button", { name: "Ask the customer" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.partner.reportSoldOut.mock.calls.map((c) => c.slice(0, 2))).toEqual([["r-main", "o-A1B2"]]);
    expect(sent()).toEqual({
      id: expect.stringMatching(/^[A-Za-z0-9_-]{8,64}$/), line: 1, item_id: "chapman", quantity: 1, note: "The mix is finished", sold_out: true,
      replacement: { item_id: "moimoi", selections: [] }, same_price: false,
    });
    expect(await screen.findByText("The customer can choose until 6:03 PM what to do about 2 × Chapman.")).toBeTruthy();
    expect(menu).toHaveBeenCalledWith({ queryKey: ["menu", "r-main"] });
  });

  it("asks before it offers something dearer for the same price", async () => {
    board = [taken()];
    show();
    const box = await chapmanIsOut();
    fireEvent.click(await box.findByRole("radio", { name: /Zobo/ }));
    const dearer = new ApiError(422, "dearer_replacement", "2 × Zobo costs ₦1,000 more. Offer it for the same price, or choose something else.", { difference_kobo: 100_000 });
    api.partner.reportSoldOut.mockRejectedValueOnce(dearer);
    fireEvent.click(box.getByRole("button", { name: "Ask the customer" }));
    expect(await box.findByText("It costs ₦1,000 more. Offer it for the same price?")).toBeTruthy();
    expect(box.getByRole("button", { name: "Ask the customer" })).toHaveProperty("disabled", true); // a second press does not say yes

    fireEvent.click(box.getByRole("button", { name: "Choose something else" }));
    expect(box.queryByText(/Offer it for the same price\?/)).toBeNull();
    expect(box.getByRole("radio", { name: "No, nothing else" })).toHaveProperty("checked", true);

    fireEvent.click(box.getByRole("radio", { name: /Zobo/ }));
    api.partner.reportSoldOut.mockRejectedValueOnce(dearer);
    fireEvent.click(box.getByRole("button", { name: "Ask the customer" }));
    fireEvent.click(await box.findByRole("button", { name: "Offer it for the same price" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.partner.reportSoldOut).toHaveBeenCalledTimes(3);
    expect(sent(2)).toMatchObject({ same_price: true, replacement: { item_id: "zobo", selections: [] } });
    expect(sent(2).id).not.toBe(sent(1).id); // another report
  });

  it("offers the same dish with another choice, which then stays on the menu", async () => {
    board = [taken()];
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Something is sold out" }));
    const box = within(screen.getByRole("dialog"));
    fireEvent.click(box.getByRole("radio", { name: /^2× Party Jollof Rice/ }));
    expect(box.getByText(/Is only one choice gone\?/)).toBeTruthy();
    fireEvent.click(await box.findByRole("radio", { name: /with another choice/ }));
    expect(box.getByRole("group", { name: "Choose your protein (choose 1)" })).toBeTruthy();
    expect(box.getByRole("radio", { name: "Fried chicken (sold out)" })).toHaveProperty("disabled", true);
    expect(box.getByRole("button", { name: "Ask the customer" })).toHaveProperty("disabled", true); // which one?
    fireEvent.click(box.getByRole("radio", { name: "Beef" }));
    const offMenu = box.getByRole("checkbox", { name: "Take it off the menu too" });
    expect(offMenu).toHaveProperty("checked", false);
    expect(offMenu).toHaveProperty("disabled", true);
    fireEvent.click(box.getByRole("button", { name: "Ask the customer" }));
    await waitFor(() => expect(api.partner.reportSoldOut).toHaveBeenCalled());
    expect(sent()).toMatchObject({
      line: 0, item_id: "jollof", quantity: 2, sold_out: false,
      replacement: { item_id: "jollof", selections: [{ group_id: "g-protein", choice_ids: ["beef"] }] },
    });
  });

  it("offers it also when these were the last ones that the shop counted, but not when it is sold out", async () => {
    const jollof = (over: Partial<MenuItem>) => ({ ...MENU, items: MENU.items.map((i) => (i.id === "jollof" ? { ...i, is_available: false, ...over } : i)) });
    board = [taken()];
    for (const [stock_left, offered] of [[0, 1], [null, 0]] as const) {
      api.partner.menu.mockResolvedValueOnce(jollof({ stock_left }));
      show();
      fireEvent.click(await screen.findByRole("button", { name: "Something is sold out" }));
      const box = within(screen.getByRole("dialog"));
      fireEvent.click(box.getByRole("radio", { name: /^2× Party Jollof Rice/ }));
      await box.findByRole("radio", { name: /Zobo/ });
      expect(box.queryAllByRole("radio", { name: /with another choice/ })).toHaveLength(offered);
      cleanup();
    }
  });

  it("says what the customer wanted when they don't want to be asked", async () => {
    board = [taken({ if_unavailable: "remove" })];
    show();
    let box = await chapmanIsOut();
    expect(box.getByText(/This customer wants it taken off and refunded\./)).toBeTruthy();
    expect(box.queryByRole("searchbox")).toBeNull();
    expect(api.partner.menu).not.toHaveBeenCalled();
    fireEvent.click(box.getByRole("button", { name: "Take it off and refund" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(sent()).toEqual({ id: expect.any(String), line: 1, item_id: "chapman", quantity: 2, note: null, sold_out: true });

    cleanup();
    board = [taken({ if_unavailable: "cancel" })];
    show();
    box = await chapmanIsOut();
    expect(box.getByText(/This customer wants the order cancelled then\./)).toBeTruthy();
    fireEvent.click(box.getByRole("button", { name: "Cancel the order and refund" }));
    await waitFor(() => expect(api.partner.reportSoldOut).toHaveBeenCalledTimes(2));
  });

  it("says that the order is cancelled without an answer when nothing else is in it", async () => {
    const gets = (text: RegExp) => screen.getByText(text).textContent!.replace(/^.*what to do\. /, "");
    board = [taken({ lines: [CHAPMAN] })];
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Something is sold out" }));
    expect(gets(/^We ask the customer/)).toBe("Without an answer in time the order is cancelled, and they get all their money back: nothing else is in it.");
    fireEvent.change(screen.getByRole("combobox", { name: "How many are missing?" }), { target: { value: "1" } }); // the other one is still there
    expect(gets(/^We ask the customer/)).toBe("Without an answer in time it comes off the order, and they get that money back.");

    cleanup();
    board = [taken({ lines: [CHAPMAN], if_unavailable: "remove" })];
    show();
    const box = await chapmanIsOut();
    expect(box.getByText("This customer wants it taken off and refunded. Nothing else is in the order, so it is cancelled, and they get all the money back.")).toBeTruthy();
    fireEvent.click(box.getByRole("button", { name: "Cancel the order and refund" }));
    await waitFor(() => expect(sent()).toMatchObject({ line: 0, quantity: 2 }));
  });

  it("says on the card what happens without an answer", async () => {
    const waits = async (over: Partial<Order>, ends: boolean) => {
      board = [taken({ actions: { ...CAN, ready: false }, ...over })];
      show();
      const card = await column("Preparing");
      expect(card.queryAllByText("Without an answer the order is cancelled: nothing else is in it.")).toHaveLength(ends ? 1 : 0);
      expect(card.queryAllByText("You can mark the order ready after that.")).toHaveLength(ends ? 0 : 1);
      cleanup();
    };
    await waits({ changes: [change()] }, false); // the rice is still in it
    await waits({ lines: [CHAPMAN], changes: [change({ line: 0 })] }, true);
    await waits({ lines: [CHAPMAN], changes: [change({ line: 0, quantity: 1 })] }, false); // the other Chapman is
    await waits({ lines: [CHAPMAN, line("straw", "Straw", { line_total_kobo: 0 })], changes: [change({ line: 0 })] }, true); // only a free thing
  });

  it("says beside the button what is still to choose", async () => {
    board = [taken()];
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Something is sold out" }));
    const box = within(screen.getByRole("dialog"));
    expect(box.getByText("Choose first: what is sold out")).toBeTruthy();
    fireEvent.click(box.getByRole("radio", { name: /^2× Chapman/ }));
    expect(box.queryByText(/^Choose first/)).toBeNull();
    fireEvent.click(await box.findByRole("radio", { name: /^Party Jollof Rice/ }));
    const missing = box.getByText("Choose first: your protein");
    expect(box.getByRole("button", { name: "Ask the customer" }).getAttribute("aria-describedby")).toBe(missing.id);
    fireEvent.click(box.getByRole("radio", { name: "Beef" }));
    expect(box.queryByText(/^Choose first/)).toBeNull();
    expect(box.getByRole("button", { name: "Ask the customer" })).toHaveProperty("disabled", false);
  });

  it("counts a report once: pressed twice, and sent again after a lost answer", async () => {
    board = [taken()];
    show();
    const box = await chapmanIsOut();
    api.partner.reportSoldOut.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    const send = box.getByRole("button", { name: "Ask the customer" });
    fireEvent.click(send);
    fireEvent.click(send);
    expect((await box.findByRole("alert")).textContent).toBe("We couldn't reach Yummy Chops.");
    expect(api.partner.reportSoldOut).toHaveBeenCalledTimes(1);
    // Closed and opened again: it is still the same report.
    fireEvent.click(box.getByRole("button", { name: "Go back" }));
    fireEvent.click(await screen.findByRole("button", { name: "Something is sold out" }));
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("radio", { name: /^2× Chapman/ }));
    expect(screen.queryByText("We couldn't reach Yummy Chops.")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Ask the customer" }));
    await waitFor(() => expect(api.partner.reportSoldOut).toHaveBeenCalledTimes(2));
    expect(sent(1).id).toBe(sent(0).id);
  });

  it("asks once more when it is gone after all, also when the answer to the first report got lost", async () => {
    board = [taken()];
    show();
    let box = await chapmanIsOut();
    api.partner.reportSoldOut.mockImplementationOnce(async () => {
      board = [taken({ actions: { ...CAN, ready: false }, changes: [change()] })]; // it did arrive
      throw new ApiError(0, "network_error", "We couldn't reach Yummy Chops.");
    });
    fireEvent.click(box.getByRole("button", { name: "Ask the customer" }));
    await box.findByRole("alert");
    await act(() => qc.invalidateQueries({ queryKey: ["orders", "r-main"] })); // the next check of the bell
    await waitFor(() => expect(box.getByRole("button", { name: "Ask the customer" })).toHaveProperty("disabled", true));
    fireEvent.click(box.getByRole("button", { name: "Go back" }));
    api.partner.withdrawSoldOut.mockImplementationOnce(async () => {
      board = [taken({ changes: [change({ state: "withdrawn", text: "You have Chapman after all.", line: null })] })];
      return {};
    });
    fireEvent.click(await screen.findByRole("button", { name: "We have it after all" }));
    await screen.findByText("You have Chapman after all.");

    box = await chapmanIsOut();
    fireEvent.click(box.getByRole("button", { name: "Ask the customer" }));
    await waitFor(() => expect(api.partner.reportSoldOut).toHaveBeenCalledTimes(2));
    const [{ id: first, ...report }, { id: second, ...again }] = [sent(0), sent(1)];
    expect(again).toEqual(report);
    expect(second).not.toBe(first); // with the old number the server would think that it knows this one
  });

  it("lets somebody pick the line again when the order has changed meanwhile", async () => {
    board = [taken({ lines: [CHAPMAN, line("chapman", "Chapman", { notes: "No ice" }), JOLLOF] })];
    show();
    const box = await chapmanIsOut();
    api.partner.reportSoldOut.mockImplementationOnce(async () => {
      board = [taken({ lines: [line("chapman", "Chapman", { notes: "No ice" }), JOLLOF] })]; // a colleague was faster
      throw new ApiError(409, "conflict", "This order has changed. Please look at it again", { field: "line" });
    });
    fireEvent.click(box.getByRole("button", { name: "Ask the customer" }));
    expect((await box.findByRole("alert")).textContent).toBe("This order has changed. Please look at it again");
    await waitFor(() => expect(box.queryByRole("radio", { name: /^2× Chapman/ })).toBeNull());
    expect(box.getByRole("alert")).toBeTruthy(); // still there
    expect(box.getByRole("radio", { name: /^1× Chapman/ })).toHaveProperty("checked", false); // the same place, another thing
    expect(box.getByRole("button", { name: "Ask the customer" })).toHaveProperty("disabled", true);
  });

  it("shows what the customer is choosing, and that the shop has it after all", async () => {
    board = [taken({
      actions: { ...CAN, ready: false },
      changes: [change({ replacement: { item_id: "moimoi", name: "Moi Moi", quantity: 2, selection_labels: [], line_total_kobo: 300_000 } })],
    })];
    show();
    const card = await column("Preparing");
    expect(card.getByText("The customer can choose until 6:03 PM what to do about 2 × Chapman.")).toBeTruthy();
    expect(card.getByText("You offered 2× Moi Moi instead.")).toBeTruthy();
    expect(card.getByRole("timer").textContent).toMatch(/^\s*(7 min 0 s|6 min 5\d s) left to choose$/);
    expect(card.queryByRole("button", { name: "Mark ready" })).toBeNull();
    fireEvent.click(card.getByRole("checkbox", { name: /Party Jollof Rice/ })); // the packing goes on
    expect(card.getByRole("checkbox", { name: /Party Jollof Rice/ })).toHaveProperty("checked", true);

    fireEvent.click(card.getByRole("button", { name: "Something is sold out" }));
    const box = within(screen.getByRole("dialog"));
    expect(box.getByRole("radio", { name: /^2× Chapman.*The customer is choosing already/ })).toHaveProperty("disabled", true);
    fireEvent.click(box.getByRole("button", { name: "Go back" }));

    const decided = new ApiError(409, "already_decided", "This is decided already: Chapman is replaced");
    api.partner.withdrawSoldOut.mockRejectedValueOnce(decided);
    fireEvent.click(card.getByRole("button", { name: "We have it after all" }));
    expect((await card.findByRole("alert")).textContent).toBe(decided.message);
    const again = vi.spyOn(qc, "invalidateQueries");
    fireEvent.click(card.getByRole("button", { name: "We have it after all" }));
    await waitFor(() => expect(api.partner.withdrawSoldOut).toHaveBeenLastCalledWith("r-main", "o-A1B2", "till-3-0001"));
    await waitFor(() => expect(again).toHaveBeenCalledWith({ queryKey: ["menu", "r-main"] })); // it may be back on the menu
  });

  it("says no more that the shop has it after all once the same thing is reported again", async () => {
    const over = { line: null, answer_by: null };
    board = [taken({
      lines: [JOLLOF], changes: [
        change({ id: "a", state: "removed", text: "1 of 3 × Chapman was sold out and is off the order.", ...over }), // it is still off
        change({ id: "b", state: "withdrawn", text: "You have Chapman after all.", ...over }),
        change({ id: "c", state: "withdrawn", item_id: "zobo", text: "You have Zobo after all.", ...over }),
        change({ id: "d", state: "withdrawn", options: ["Size: Large"], text: "You have large Chapman after all.", ...over }), // another one
        change({ id: "e", state: "removed", text: "2 × Chapman was sold out and is off the order.", ...over }),
      ],
    })];
    show();
    const card = await column("Preparing");
    expect(within(card.getByRole("list", { name: "What was sold out" })).getAllByRole("listitem").map((li) => li.textContent!.trim())).toEqual([
      "1 of 3 × Chapman was sold out and is off the order.", "You have Zobo after all.", "You have large Chapman after all.",
      "2 × Chapman was sold out and is off the order.",
    ]);
    cleanup();
    board = [taken({ actions: { ...CAN, ready: false }, changes: [change({ id: "b", state: "withdrawn", text: "You have Chapman after all.", ...over }), change()] })];
    show();
    expect(await screen.findByText("The customer can choose until 6:03 PM what to do about 2 × Chapman.")).toBeTruthy();
    expect(screen.queryByText("You have Chapman after all.")).toBeNull();
  });

  it("leaves the time out when this computer's clock can't be right, and says how the others ended", async () => {
    board = [taken({
      actions: { ...CAN, ready: false }, lines: [CHAPMAN],
      changes: [
        change({ line: 0, asked_at: "2031-01-01T00:00:00Z", answer_by: "2031-01-01T00:08:00Z" }),
        change({ id: "b", state: "removed", text: "Malt drink was sold out and is off the order.", line: null }),
        change({ id: "c", state: "withdrawn", text: "You have Zobo after all.", line: null }),
      ],
    })];
    show();
    const card = await column("Preparing");
    expect(card.queryByRole("timer")).toBeNull();
    expect(within(card.getByRole("list", { name: "What was sold out" })).getAllByRole("listitem").map((li) => li.textContent!.trim()))
      .toEqual(["Malt drink was sold out and is off the order.", "You have Zobo after all."]);
    // Nothing is left to report: the only line is the one they are asked about.
    expect(card.queryByRole("button", { name: "Something is sold out" })).toBeNull();
  });

  it("drops the ticks of an order whose lines changed, because they go by the place of a line", async () => {
    board = [taken(), taken({ id: "o-B", short_code: "B" })];
    show();
    const ticked = (code: string) => within(document.getElementById(`order-${code}`)!).getAllByRole("checkbox").map((c) => (c as HTMLInputElement).checked);
    await screen.findByText("#B");
    for (const id of ["o-A1B2", "o-B"]) fireEvent.click(within(document.getElementById(`order-${id}`)!).getAllByRole("checkbox")[0]!);
    expect([ticked("o-A1B2"), ticked("o-B")]).toEqual([[true, false], [true, false]]);
    board = [taken({ lines: [CHAPMAN] }), board[1]!];
    await qc.invalidateQueries({ queryKey: ["orders", "r-main"] });
    await waitFor(() => expect(ticked("o-A1B2")).toEqual([false]));
    expect(ticked("o-B")).toEqual([true, false]);
  });

  it("can still ask the customer when the menu can't be loaded", async () => {
    api.partner.menu.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    board = [taken()];
    show();
    const box = await chapmanIsOut();
    expect(await box.findByText("We couldn't reach Yummy Chops.")).toBeTruthy();
    expect(box.getByRole("button", { name: "Ask the customer" })).toHaveProperty("disabled", false);
    fireEvent.click(box.getByRole("button", { name: "Try again" }));
    expect(await box.findByRole("radio", { name: /Zobo/ })).toBeTruthy();
  });
});
