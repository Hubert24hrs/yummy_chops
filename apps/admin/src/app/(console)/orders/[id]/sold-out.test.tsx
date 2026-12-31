import { ApiError, type MenuItem, type Order, type OrderChange, type OrderMove, type PricedLine, type SoldOutReport } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

const today = new Date().toLocaleDateString("en-CA", { timeZone: "Africa/Lagos" });
/** A time of today in Lagos. */
const at = (time: string) => new Date(`${today}T${time}:00+01:00`).toISOString();
const line = (item_id: string, name: string, over: Partial<PricedLine> = {}) =>
  ({ item_id, name, quantity: 1, unit_price_kobo: 250_000, line_total_kobo: 250_000, selections: [], selection_labels: [], ...over }) as PricedLine;
const JOLLOF = line("jollof", "Party Jollof Rice", {
  quantity: 2, selections: [{ group_id: "g-protein", choice_ids: ["chicken"] }], selection_labels: ["Choose your protein: Fried chicken"],
});
const CHAPMAN = line("chapman", "Chapman", { quantity: 2 });
const order = (over: object = {}) => ({
  id: "o1", short_code: "AP3YAH", restaurant_id: "r1", vertical: "food", status: "rider_assigned", lines: [JOLLOF, CHAPMAN], if_unavailable: "ask", changes: [], parcel: null,
  waybill: null, ...over,
}) as unknown as Order;
const change = (over: Partial<OrderChange> = {}): OrderChange => ({
  id: "c1", item_id: "chapman", name: "Chapman", options: [], quantity: 2, replacement: null, allergies: [], note: null, state: "waiting", asked_at: at("14:10"),
  answer_by: at("14:18"), answered_at: null, answered_by: null, refund_kobo: 0, text: "The customer can choose until 2:18 PM what to do about 2 × Chapman.", line: 1, refund_id: null, ...over,
});
const READY: OrderMove = { to: "ready_for_pickup", label: "Mark as ready", needs_refund_amount: false, needs_confirmation: false };
const CALL_OFF: OrderMove = { ...READY, to: "refund_pending", label: "Cancel and refund the customer" };
const item = (id: string, name: string, over: object = {}) =>
  ({ id, name, category_id: "drinks", price_kobo: 250_000, is_active: true, is_available: true, option_group_ids: [], requires_prescription: false, stock_left: null, ...over }) as unknown as MenuItem;
const MENU = {
  restaurant: {}, categories: [],
  items: [
    item("jollof", "Party Jollof Rice", { category_id: "mains", price_kobo: 550_000, option_group_ids: ["g-protein"] }), item("moimoi", "Moi Moi", { category_id: "mains", price_kobo: 150_000 }),
    item("chapman", "Chapman"), item("zobo", "Zobo", { unit_label: "50 cl", price_kobo: 300_000 }), item("malt", "Malt drink", { is_available: false }),
  ],
  option_groups: [{ id: "g-protein", name: "Choose your protein", min_select: 1, max_select: 1, choices: [
    { id: "chicken", name: "Fried chicken", price_delta_kobo: 0, is_available: false }, { id: "beef", name: "Beef", price_delta_kobo: 20_000, is_available: true },
  ] }],
};

let now: { order: Order; moves: OrderMove[] };
let permissions: string[];
const api = {
  me: { get: vi.fn(async () => ({ permissions })) },
  admin: { order: vi.fn(async () => ({ ...now })) }, // each answer is a new one, as from the server
  partner: {
    menu: vi.fn(async (_shop: string) => MENU),
    reportSoldOut: vi.fn(async (_shop: string, _order: string, _report: SoldOutReport) => ({})),
    withdrawSoldOut: vi.fn(async (_shop: string, _order: string, _change: string) => ({})),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));

const { SoldOutCard } = await import("./sold-out");
/** The card on a page that reads the order again, like the real one. */
function Page() {
  const found = useQuery({ queryKey: ["admin-order", "o1"], queryFn: () => api.admin.order() });
  return found.data ? <div tabIndex={-1}><h1>Order</h1><SoldOutCard {...found.data} /></div> : null;
}
async function show() {
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><Page /></QueryClientProvider>);
  await screen.findByRole("heading", { name: "Order" });
  await waitFor(() => expect(api.me.get).toHaveBeenCalled());
}
const report = () => screen.findByRole("button", { name: "Something is sold out" });
async function dialog(what?: RegExp) {
  fireEvent.click(await report());
  const box = within(screen.getByRole("dialog", { name: "Something is sold out in #AP3YAH" }));
  if (what) fireEvent.click(box.getByRole("radio", { name: what }));
  return box;
}
const closed = () => waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
const sent = (call = 0) => api.partner.reportSoldOut.mock.calls[call]![2];

beforeEach(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
  now = { order: order(), moves: [READY, CALL_OFF] };
  permissions = ["orders:read_all", "orders:intervene"];
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("what was sold out after the order (ADR-0046)", () => {
  it("is told with all its times, what was offered, and what goes back", async () => {
    now.order = order({ changes: [
      change({
        note: "The mix is finished", allergies: ["egg"], options: ["Large"],
        replacement: { item_id: "zobo", name: "Zobo", quantity: 2, selection_labels: ["Size: Small"], line_total_kobo: 600_000 },
      }),
      change({
        id: "c2", name: "Dodo", quantity: 1, state: "removed", answered_at: at("14:12"), answered_by: "customer", refund_kobo: 263_437, refund_id: "ref-1", line: null,
        text: "Dodo was sold out and is off the order.", refund_parts: { food: 250_000, service: 12_500, vat: 937 },
      }),
      change({ id: "c3", name: "Malt drink", quantity: 1, state: "removed", answered_at: at("14:18"), answered_by: "nobody", refund_kobo: 100_000, line: null, text: "Malt drink was sold out and is off the order. The customer did not answer in time." }),
      change({ id: "c4", name: "Moi Moi", quantity: 1, state: "withdrawn", answered_at: at("14:13"), answered_by: "shop", line: null, text: "Jollof Junction has Moi Moi after all." }),
      change({ id: "c5", name: "Fanta", quantity: 1, state: "withdrawn", answered_at: at("14:14"), line: null, text: "Fanta was sold out." }),
      change({ id: "c6", name: "Coke", quantity: 1, state: "removed", answered_at: at("14:15"), answered_by: "rule", answer_by: null, line: null, text: "Coke was sold out and is off the order." }),
    ] });
    await show();
    const told = screen.getAllByRole("listitem").map((li) => li.textContent);
    expect(told).toEqual([
      "The customer can choose until 2:18 PM what to do about 2 × Chapman.What2× Chapman · LargeReported2:10 PMOffered instead2× Zobo · Size: Small, ₦6,000"
        + "May contain, and the customer is allergic to iteggNote for the customer“The mix is finished”The customer can answer until2:18 PMThe shop has it after all",
      "Dodo was sold out and is off the order.What1× DodoReported2:10 PMThe customer could answer until2:18 PMDecided2:12 PM, by the customer"
        + "Money back₦2,634.37Items ₦2,500 · Service fees ₦125 · VAT ₦9.37",
      "Malt drink was sold out and is off the order. The customer did not answer in time.What1× Malt drinkReported2:10 PMThe customer could answer until2:18 PM"
        + "Decided2:18 PM, the customer did not answer in timeMoney back₦1,000 Not sent yet.",
      "Jollof Junction has Moi Moi after all.What1× Moi MoiReported2:10 PMThe customer could answer until2:18 PMDecided2:13 PM, the shop has it",
      "Fanta was sold out.What1× FantaReported2:10 PMThe customer could answer until2:18 PMDecided2:14 PM, the order ended first",
      "Coke was sold out and is off the order.What1× CokeReported2:10 PMDecided2:15 PM, as the customer chose when they ordered",
    ]);
  });

  it("can only be reported or taken back by who may step into orders", async () => {
    permissions = ["orders:read_all"];
    now.order = order({ changes: [change()] });
    await show();
    expect(await screen.findByText(/The customer can choose until 2:18 PM/)).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("is not there for an order that the shop is finished with, a package, or an answer from before", async () => {
    for (const [over, moves] of [
      [{ status: "ready_for_pickup" }, [CALL_OFF]], [{ vertical: "parcel", parcel: { size: "small" } }, [READY]], [{ changes: undefined, if_unavailable: undefined }, []],
    ] as const) {
      now = { order: order(over), moves: [...moves] };
      await show();
      await new Promise((done) => setTimeout(done, 20));
      expect(screen.queryByText("Sold out after the order")).toBeNull();
      cleanup();
    }
  });
});

describe("something is sold out, said for the shop", () => {
  it("asks the customer, and offers something else from the shop's menu, once", async () => {
    await show();
    const box = await dialog();
    expect(box.getByRole("button", { name: "Ask the customer" })).toHaveProperty("disabled", true); // which thing?
    fireEvent.click(box.getByRole("radio", { name: /^2× Chapman/ }));
    await box.findByRole("radio", { name: /Zobo/ });
    // First what is on the same shelf; not the missing thing itself, nor what is sold out too.
    expect(box.getAllByRole("radio").slice(2).map((r) => r.closest("label")!.textContent)).toEqual(["No, nothing else", "Zobo50 cl₦3,000", "Party Jollof Rice₦5,500", "Moi Moi₦1,500"]);
    fireEvent.change(box.getByRole("searchbox", { name: "Search the shop's menu" }), { target: { value: "moi" } });
    expect(box.queryByRole("radio", { name: /Zobo/ })).toBeNull();
    fireEvent.click(box.getByRole("radio", { name: /Moi Moi/ }));
    fireEvent.change(box.getByRole("combobox", { name: "How many are missing?" }), { target: { value: "1" } });
    fireEvent.change(box.getByRole("textbox", { name: "A note for the customer (optional)" }), { target: { value: " The mix is finished " } });
    expect(box.getByRole("checkbox", { name: "Take it off the shop's menu too" })).toHaveProperty("checked", true);
    api.partner.reportSoldOut.mockImplementationOnce(async () => { now = { order: order({ changes: [change()] }), moves: [CALL_OFF] }; return {}; });
    const ask = box.getByRole("button", { name: "Ask the customer" });
    fireEvent.click(ask);
    fireEvent.click(ask);
    await closed();
    expect(api.partner.menu.mock.calls).toEqual([["r1"]]);
    expect(api.partner.reportSoldOut.mock.calls).toEqual([["r1", "o1", {
      id: expect.stringMatching(/^[A-Za-z0-9_-]{8,64}$/), line: 1, item_id: "chapman", quantity: 1, note: "The mix is finished", sold_out: true,
      replacement: { item_id: "moimoi", selections: [] }, same_price: false,
    }]]);
    expect(screen.getByText(/The customer can choose until 2:18 PM/)).toBeTruthy();

    // There is one question at a time for each thing.
    const again = await dialog();
    expect(again.getByRole("radio", { name: /^2× Chapman.*The customer is choosing already$/ })).toHaveProperty("disabled", true);
  });

  it("offers something dearer for the same price only after another yes", async () => {
    await show();
    const box = await dialog(/^2× Chapman/);
    fireEvent.click(await box.findByRole("radio", { name: /Zobo/ }));
    const dearer = new ApiError(422, "dearer_replacement", "2 × Zobo costs ₦1,000 more. Offer it for the same price, or choose something else.", { difference_kobo: 100_000 });
    api.partner.reportSoldOut.mockRejectedValueOnce(dearer);
    fireEvent.click(box.getByRole("button", { name: "Ask the customer" }));
    expect(await box.findByText("It costs ₦1,000 more. Offer it for the same price?")).toBeTruthy();
    expect(box.getByRole("button", { name: "Ask the customer" })).toHaveProperty("disabled", true);
    fireEvent.click(box.getByRole("button", { name: "Choose something else" }));
    expect(box.queryByText(/Offer it for the same price\?/)).toBeNull();
    fireEvent.click(box.getByRole("radio", { name: /Zobo/ }));
    api.partner.reportSoldOut.mockRejectedValueOnce(dearer);
    fireEvent.click(box.getByRole("button", { name: "Ask the customer" }));
    fireEvent.click(await box.findByRole("button", { name: "Offer it for the same price" }));
    await closed();
    expect(sent(2)).toMatchObject({ same_price: true, replacement: { item_id: "zobo", selections: [] } });
    expect(sent(2).id).not.toBe(sent(1).id);
  });

  it("offers the same thing with another choice, which then stays on the menu", async () => {
    await show();
    const box = await dialog(/^2× Party Jollof Rice/);
    expect(box.getByText(/Is only one choice of it gone\? Then take this tick away\./)).toBeTruthy();
    fireEvent.click(await box.findByRole("radio", { name: /with another choice/ }));
    expect(box.getByRole("group", { name: "Choose your protein (choose 1)" })).toBeTruthy();
    expect(box.getByRole("radio", { name: "Fried chicken (sold out)" })).toHaveProperty("disabled", true);
    expect(box.getByRole("button", { name: "Ask the customer" })).toHaveProperty("disabled", true); // which one?
    fireEvent.click(box.getByRole("radio", { name: /^Beef/ }));
    expect(box.getByRole("checkbox", { name: "Take it off the shop's menu too" })).toHaveProperty("disabled", true);
    fireEvent.click(box.getByRole("button", { name: "Ask the customer" }));
    await closed();
    expect(sent()).toMatchObject({
      line: 0, item_id: "jollof", quantity: 2, sold_out: false, replacement: { item_id: "jollof", selections: [{ group_id: "g-protein", choice_ids: ["beef"] }] },
    });
  });

  it("says before the press what the customer wanted, when they did not want to be asked", async () => {
    now.order = order({ if_unavailable: "remove" });
    await show();
    let box = await dialog(/^2× Chapman/);
    expect(box.getByText(/This customer wants it taken off and refunded\./)).toBeTruthy();
    expect(box.queryByRole("searchbox")).toBeNull();
    fireEvent.click(box.getByRole("button", { name: "Take it off and refund" }));
    await closed();
    expect(sent()).toEqual({ id: expect.any(String), line: 1, item_id: "chapman", quantity: 2, note: null, sold_out: true });

    cleanup();
    now.order = order({ if_unavailable: "cancel" });
    await show();
    box = await dialog(/^2× Chapman/);
    expect(box.getByText(/This customer wants the order cancelled then\./)).toBeTruthy();
    expect(box.queryByRole("button", { name: "Cancel" })).toBeNull(); // which of the two would it be?
    expect(box.getByRole("button", { name: "Keep the order" })).toBeTruthy();
    fireEvent.click(box.getByRole("button", { name: "Cancel the order and refund" }));
    await closed();
    expect(api.partner.reportSoldOut).toHaveBeenCalledTimes(2);
    expect(api.partner.menu).not.toHaveBeenCalled();
  });

  it("is the same report when it is sent again after a lost answer, and what went wrong is told also without the dialog", async () => {
    await show();
    const box = await dialog(/^2× Chapman/);
    api.partner.reportSoldOut.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    fireEvent.click(box.getByRole("button", { name: "Ask the customer" }));
    expect(await box.findByText("We couldn't reach Yummy Chops.")).toBeTruthy();
    fireEvent.click(box.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByText("We couldn't reach Yummy Chops.")).toBeTruthy();
    const again = await dialog(/^2× Chapman/);
    expect(screen.queryByText("We couldn't reach Yummy Chops.")).toBeNull();
    fireEvent.click(again.getByRole("button", { name: "Ask the customer" }));
    await closed();
    expect(sent(1).id).toBe(sent(0).id);
  });

  it("has to be picked again when the order has changed meanwhile", async () => {
    await show();
    const box = await dialog(/^2× Chapman/);
    api.partner.reportSoldOut.mockImplementationOnce(async () => {
      now.order = order({ lines: [CHAPMAN, line("zobo", "Zobo")] }); // somebody was faster
      throw new ApiError(409, "conflict", "This order has changed. Please look at it again", { field: "line" });
    });
    fireEvent.click(box.getByRole("button", { name: "Ask the customer" }));
    expect(await box.findByText("This order has changed. Please look at it again")).toBeTruthy();
    expect(await box.findByRole("radio", { name: /^1× Zobo/ })).toHaveProperty("checked", false);
    expect(box.getByRole("button", { name: "Ask the customer" })).toHaveProperty("disabled", true);
  });

  it("can be sent without an offer when the menu can't be read, and the menu can be asked for again", async () => {
    api.partner.menu.mockRejectedValueOnce(new ApiError(500, "internal", "The menu is not there right now"));
    await show();
    const box = await dialog(/^2× Chapman/);
    expect(await box.findByText("The menu is not there right now")).toBeTruthy();
    expect(box.getByRole("button", { name: "Ask the customer" })).toHaveProperty("disabled", false);
    fireEvent.click(box.getByRole("button", { name: "Try again" }));
    expect(await box.findByRole("radio", { name: /Zobo/ })).toBeTruthy();
  });

  it("can be taken back while the customer has not answered, once; after that the answer counts", async () => {
    now = { order: order({ changes: [change()] }), moves: [CALL_OFF] };
    await show();
    api.partner.withdrawSoldOut.mockImplementationOnce(async () => {
      now = { order: order({ changes: [change({ state: "accepted", answered_at: at("14:12"), answered_by: "customer", line: null, text: "The customer chose Zobo instead of 2 × Chapman." })] }), moves: [READY] };
      throw new ApiError(409, "already_decided", "This is decided already: Chapman is replaced", { state: "accepted" });
    });
    const back = await screen.findByRole("button", { name: "The shop has it after all: Chapman" });
    fireEvent.click(back);
    fireEvent.click(back);
    expect(await screen.findByText("This is decided already: Chapman is replaced")).toBeTruthy();
    expect(await screen.findByText("The customer chose Zobo instead of 2 × Chapman.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /The shop has it after all/ })).toBeNull();
    expect(api.partner.withdrawSoldOut.mock.calls).toEqual([["r1", "o1", "c1"]]);
  });
});
