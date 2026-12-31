import { ApiError, type Restaurant, type ShopRecord } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

const today = new Date().toLocaleDateString("en-CA", { timeZone: "Africa/Lagos" });
/** A time of today in Lagos. */
const at = (time: string) => new Date(`${today}T${time}:00+01:00`).toISOString();
const order = (n: number, over: Partial<ShopRecord["counted"][number]> = {}) =>
  ({ order_id: `o${n}`, code: `CODE${n}`, at: at(`14:0${n}`), why: ["late"], text: ["It needed longer than it said"], reason: null, not_counted: null, ...over });
const RECORD: ShopRecord = {
  restaurant: { id: "r1", name: "Jollof Junction", status: "active" }, days: 45,
  figures: {
    orders: { received: 25, accepted: 22, rejected: 1, unanswered: 2, called_off: 1, cancelled_by_customers: 3, sold_out: 4, late: 5, completed: 20, wrong: 6, not_counted: 7 },
    acceptance_rate: 0.88, accept_minutes: 0.4, prep_minutes: 23.4, keeping_rate: 0.955, late_rate: 0.227, correct_rate: 0.7, reasons: [{ text: "Something was sold out", count: 1 }, { text: "The kitchen is closed", count: 1 }],
  },
  reliability: { score: 81, orders: 25, parts: { accepting: 0.88, keeping: 0.955, on_time: 0.773, correct: 0.7, rating: null } },
  rules: { days: 45, min_orders: 10, late_tolerance_minutes: 8, weights: { accepting: 30, keeping: 20, on_time: 20, correct: 25, rating: 5 }, affects_listing: false, low_score: 60 },
  complaints: { missing_item: 2, substitution: 1, something_new: 1 }, rating: 0, rating_count: 0,
  counted: [
    order(1, { why: ["called_off", "late"], text: ["It called the order off after taking it", "It needed longer than it said"], reason: "The kitchen is closed" }),
    order(2, { not_counted: { reason: "The street was flooded", by: "u7", by_name: "Tola", at: at("15:05") } }),
  ],
  counted_total: 2,
};
const SHOP = {
  id: "r1", name: "Jollof Junction", branch_name: "Lekki", address: "12 Admiralty Way, Lekki Phase 1", business_id: "YCB-7KQ2MX", phone: "+2348000000101", manager_phone: "+2348000000102",
  is_accepting_orders: false, paused_until: at("15:00"),
} as Restaurant;

let record: (days?: number) => ShopRecord;
let permissions: string[];
const api = {
  me: { get: vi.fn(async () => ({ permissions })) },
  admin: {
    restaurantRecord: vi.fn(async (_id: string, days?: number) => record(days)),
    restaurants: vi.fn(async (): Promise<Restaurant[]> => [{ ...SHOP, id: "r2", branch_name: "Ikeja" }, SHOP]),
    setRestaurantStatus: vi.fn(async (_id: string, _status: string, _reason: string): Promise<void> => undefined),
    excludeFromScore: vi.fn(async (_id: string, _excluded: boolean, _reason?: string) => ({})),
    shopPeople: vi.fn(async (_id: string) => []),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));

const { default: ShopPage } = await import("./page");
const params = Object.assign(Promise.resolve({ id: "r1" }), { status: "fulfilled", value: { id: "r1" } });
const open = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><Suspense><ShopPage params={params} /></Suspense></QueryClientProvider>);
async function show() {
  open();
  return screen.findByRole("heading", { name: "Jollof Junction, Lekki branch" });
}
/** What stands under a heading, line by line. */
const under = (heading: string) => [...screen.getByRole("heading", { name: heading }).parentElement!.querySelector("dl")!.children].map((row) => row.textContent);
/** As a person does it: what is pressed has the focus. */
function press(name: string) {
  const button = screen.getByRole("button", { name });
  button.focus();
  fireEvent.click(button);
}
const figure = (label: string) => screen.getByText(label, { selector: "p" }).parentElement!.textContent;
const orders = () => within(screen.getByRole("heading", { name: "Orders that counted against it" }).closest("section")!).queryAllByRole("listitem");

beforeEach(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
  record = () => RECORD;
  permissions = ["restaurants:manage", "support:manage"];
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("the team's page of a shop (ADR-0043)", () => {
  it("shows who works there to administrators only: nobody else gives roles", async () => {
    await show();
    await screen.findByText("Requests about this shop, and what it said to them"); // what this person may do is known
    expect(screen.queryByRole("heading", { name: "Who works here" })).toBeNull();
    expect(api.admin.shopPeople).not.toHaveBeenCalled();
    cleanup();
    permissions = [...permissions, "users:manage_roles"];
    await show();
    expect(await screen.findByRole("heading", { name: "Who works here" })).toBeTruthy();
    expect(api.admin.shopPeople.mock.calls).toEqual([["r1"]]);
  });

  it("shows its score and what that is made of, its figures, and the reasons and complaints behind them", async () => {
    await show();
    expect(screen.getByText("81").textContent).toBe("81 of 100");
    expect(screen.getByText("From the orders of the last 45 days that it took, turned down or did not answer: 25.")).toBeTruthy();
    expect(under("Score")).toEqual([
      "It takes its ordersTurning one down, or not answering in time, counts against it.88%Weight 30",
      "It keeps the orders it tookAnd does not call them off later.96%Weight 20",
      "It is ready in timeAt most 8 minutes after the time it said first.77%Weight 20",
      "It makes no mistakesNothing missing or wrong that it had to pay for.70%Weight 25",
      "Customers like itNobody has rated it yet.No data yetWeight 5",
    ]);
    expect(screen.getByText(/Only our team sees the score\. It does not change what customers see\.$/)).toBeTruthy();
    expect(["Orders taken", "Orders kept", "Late orders", "No mistakes", "Time to answer", "Time to get ready", "Rating"].map(figure)).toEqual([
      "Orders taken88%Of those it took, turned down or did not answer", "Orders kept96%Of those it took: not called off later",
      "Late orders23%Ready more than 8 minutes after the time it said first", "No mistakes70%Of the finished ones: nothing missing or wrong",
      "Time to answerUnder 1 minHalf of the orders sooner", "Time to get ready23 minFrom taking an order. Half of them sooner", "RatingNo data yet0 ratings in all",
    ]);
    expect(under("Its orders").map((row) => row?.match(/\d+$/)?.[0])).toEqual(["25", "22", "1", "2", "1", "3", "4", "5", "20", "6", "7"]);
    expect(under("Why it turned orders down or called them off")).toEqual(["Something was sold out1", "The kitchen is closed1"]);
    expect(under("What customers complained about")).toEqual(["Something is missing2", "Something was replaced without asking1", "something new1"]);
  });

  it("says where it is, how to call it, that it pauses, and leads to its orders and to what people asked about it", async () => {
    await show();
    expect(screen.getByText("12 Admiralty Way, Lekki Phase 1 · Business YCB-7KQ2MX")).toBeTruthy();
    expect(screen.getByText("Paused until 3:00 PM")).toBeTruthy();
    const link = (name: string) => screen.getByRole("link", { name }).getAttribute("href");
    expect([link("Call the shop: +2348000000101"), link("Call the manager: +2348000000102"), link("All shops"), link("Order #CODE1")]).toEqual(
      ["tel:+2348000000101", "tel:+2348000000102", "/restaurants", "/orders/o1"],
    );
    expect((await screen.findByRole("link", { name: "Requests about this shop, and what it said to them" })).getAttribute("href")).toBe("/support?show=every&shop=r1");
    cleanup();
    permissions = ["restaurants:manage"];
    await show();
    await act(async () => { await api.me.get.mock.results.at(-1)!.value; }); // what the role allows is known now
    expect(screen.queryByRole("link", { name: /Requests about this shop/ })).toBeNull();
  });

  it("has no score before there are enough orders, says so, and opens an older answer", async () => {
    const { sold_out: _, ...counts } = RECORD.figures.orders;
    record = () => ({
      ...RECORD, figures: { ...RECORD.figures, orders: counts, reasons: [] }, complaints: {}, reliability: { score: null, orders: 4, parts: {} }, rating: 4.72, rating_count: 1,
      rules: { ...RECORD.rules, affects_listing: true, low_score: 55 }, counted: [], counted_total: 0,
    });
    await show();
    expect(screen.getByText("Not enough orders yet")).toBeTruthy();
    expect(screen.getByText("A score needs 10 orders that the shop took, turned down or did not answer. In the last 45 days it had 4.")).toBeTruthy();
    expect(screen.getByText(/Under 55 a shop comes after others that are as near to the customer\.$/)).toBeTruthy();
    expect(screen.getByText("4.7 of 5 stars, from 1 rating in all.")).toBeTruthy();
    for (const none of ["It turned nothing down and called nothing off.", "No complaints.", "No order counted against it"]) expect(screen.getByText(none)).toBeTruthy();
    expect(under("Its orders").some((row) => row?.startsWith("Something was sold out"))).toBe(false);
  });

  it("can show the figures of other days; the score stays that of the days in the settings", async () => {
    record = (days) => (days === undefined ? RECORD : { ...RECORD, days, figures: { ...RECORD.figures, acceptance_rate: 0.5 }, reliability: { score: 12, orders: 3, parts: {} }, counted_total: 312 });
    await show();
    const days = screen.getByRole<HTMLSelectElement>("combobox", { name: "Figures of" });
    expect([days.value, ...within(days).getAllByRole("option").map((o) => o.textContent)]).toEqual(["45", "The last 7 days", "The last 30 days", "The last 45 days", "The last 90 days"]);
    fireEvent.change(days, { target: { value: "90" } });
    await waitFor(() => expect(figure("Orders taken")).toContain("50%"));
    expect(screen.getByText("81").textContent).toBe("81 of 100");
    expect(screen.getByText(/^In the last 90 days\. If one was not the shop's fault/)).toBeTruthy();
    expect(screen.getByText("These are the latest 2 of 312.")).toBeTruthy();

    api.admin.restaurantRecord.mockRejectedValueOnce(new ApiError(503, "unavailable", "The figures are not there right now"));
    fireEvent.change(days, { target: { value: "7" } });
    expect(await screen.findByText("The figures are not there right now")).toBeTruthy();
    expect(screen.getByText("81").textContent).toBe("81 of 100");
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(figure("Orders taken")).toContain("50%"));
    fireEvent.change(days, { target: { value: "45" } });
    expect(figure("Orders taken")).toContain("88%");
    expect(api.admin.restaurantRecord.mock.calls.map(([, n]) => n)).toEqual([undefined, 90, 7, 7]);
  });

  it("leaves an order out that was not the shop's fault, and reads everything again", async () => {
    await show();
    expect(orders().map((li) => li.textContent)).toEqual([
      "Order #CODE12:01 PMIt called the order off after taking itIt needed longer than it saidReason: The kitchen is closedLeave out",
      "Order #CODE22:02 PMIt needed longer than it saidDoes not count for the shop: “The street was flooded” (Tola, 3:05 PM)Count it again",
    ]);
    press("Leave out: order #CODE1");
    const box = within(screen.getByRole("dialog", { name: "Leave order #CODE1 out?" }));
    fireEvent.change(box.getByLabelText("Why was it not the shop's fault?"), { target: { value: "No power in the street" } });
    api.admin.excludeFromScore.mockImplementationOnce(async () => {
      record = () => ({ ...RECORD, reliability: { ...RECORD.reliability, score: 93 }, counted: [order(1, { not_counted: { reason: "No power in the street", by: "u8", by_name: null, at: at("15:10") } })] });
      return {};
    });
    fireEvent.click(box.getByRole("button", { name: "Leave it out" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.admin.excludeFromScore.mock.calls).toEqual([["o1", true, "No power in the street"]]);
    expect(screen.getByText("93").textContent).toBe("93 of 100");
    expect(orders().map((li) => li.textContent)).toEqual([expect.stringContaining("Does not count for the shop: “No power in the street” (our team, 3:10 PM)Count it again")]);
    await waitFor(() => expect(orders()[0]!.contains(document.activeElement)).toBe(true)); // the focus stays with this order
  });

  it("is suspended for a reason, and shows what the server says then", async () => {
    await show();
    press("Suspend: Jollof Junction, Lekki branch");
    const box = within(screen.getByRole("dialog", { name: "Suspend Jollof Junction, Lekki branch?" }));
    fireEvent.change(box.getByLabelText("Reason (required)"), { target: { value: "Spoiled food twice" } });
    api.admin.setRestaurantStatus.mockImplementationOnce(async () => { record = () => ({ ...RECORD, restaurant: { ...RECORD.restaurant, status: "suspended" } }); });
    fireEvent.click(box.getByRole("button", { name: "Suspend it" }));
    expect(await screen.findByText("Suspended")).toBeTruthy();
    expect(api.admin.setRestaurantStatus.mock.calls).toEqual([["r1", "suspended", "Spoiled food twice"]]);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.queryByText(/^Paused/)).toBeNull();
    press("Activate: Jollof Junction, Lekki branch");
    expect(within(screen.getByRole("dialog")).getByText(/^Branches that were suspended with it stay suspended/)).toBeTruthy();
  });

  it("opens without the list of shops, and can be asked for again when there is nothing", async () => {
    api.admin.restaurants.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    api.admin.restaurantRecord.mockRejectedValueOnce(new ApiError(503, "unavailable", "The figures are not there right now"));
    open();
    expect(await screen.findByText("The figures are not there right now")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { name: "Jollof Junction" })).toBeTruthy();
    expect(screen.queryByRole("link", { name: /^Call/ })).toBeNull();
    expect(screen.getByText("We couldn't reach Yummy Chops.")).toBeTruthy(); // its address and number are missing, and why
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("link", { name: "Call the shop: +2348000000101" })).toBeTruthy();
  });

  it("says that a shop does not exist, and leads back to the others", async () => {
    api.admin.restaurantRecord.mockRejectedValueOnce(new ApiError(404, "not_found", "Restaurant not found"));
    open();
    expect((await screen.findByRole("alert")).textContent).toContain("This shop does not exist");
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
    expect(screen.getByRole("link", { name: "All shops" }).getAttribute("href")).toBe("/restaurants");
  });
});
