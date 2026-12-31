import { ApiError, type AuditEvent } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

const REASON = "Two customers got cold food on 24 December, and the shop did not pick up the phone.\nThe owner promised to call back on Monday.";
const event = (id: string, over: Partial<AuditEvent> = {}): AuditEvent => ({
  id, occurred_at: "2026-12-24T12:00:00Z", actor_id: "bola", actor_roles: ["operations_manager"], action: "restaurant.status_changed", resource_type: "restaurant",
  resource_id: "shop-1", details: { status: "suspended", reason: REASON }, ...over,
});
const audit = vi.fn(async (_asked: Record<string, unknown>): Promise<AuditEvent[]> => [event("e1")]);
const team = vi.fn(async () => [{ uid: "bola", name: "Bola Ade", email: "bola@example.com" }, { uid: "ada", name: null, email: "ada@example.com" }]);
const supportPeople = vi.fn(async () => [{ uid: "bola", name: "Bola A." }]);
let permissions: string[];
const me = { get: async () => ({ uid: "me-1", roles: [], permissions }) };
vi.mock("next/link", () => ({ default: ({ href, children, ...rest }: { href: string; children: ReactNode }) => <a href={href} {...rest}>{children}</a> }));
vi.mock("@/lib/api", () => ({ useApi: () => ({ me, admin: { audit, team, supportPeople } }) }));

const { default: AuditPage } = await import("./page");
const ADMIN = ["audit:read", "orders:read_all", "users:read", "restaurants:manage", "riders:manage", "support:manage", "users:manage_roles"];
/** The page, once it is known who looks at it. */
async function show(may: string[] = ADMIN) {
  permissions = may;
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><AuditPage /></QueryClientProvider>);
  await waitFor(() => expect(qc.getQueryData(["me"])).toBeTruthy());
  await act(async () => { await new Promise((done) => setTimeout(done)); });
  return qc;
}
// Not by their roles: among hundreds of records that takes jsdom longer than a test may.
const rows = () => [...document.querySelectorAll<HTMLElement>("tbody tr")];
const summary = () => document.querySelector('[role="status"]')!.textContent;
const button = (name: string) => screen.getByRole<HTMLButtonElement>("button", { name });
const set = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const asked = () => audit.mock.calls.at(-1)![0];
const NOTHING = { actor_id: "", resource_type: "", resource_id: "", since: "", until: "", limit: 500 };

beforeEach(() => { audit.mockReset(); }); // back to one record
afterEach(() => { cleanup(); vi.useRealTimers(); vi.clearAllMocks(); });

describe("the audit log", () => {
  it("says who did what and when, with the whole reason", async () => {
    await show();
    await waitFor(() => expect(rows()).toHaveLength(1));
    const row = within(rows()[0]!);
    expect(asked()).toEqual(NOTHING);
    expect(row.getByText("24 Dec 2026, 1:00 PM")).toBeTruthy(); // in Lagos
    expect(row.getByText("Shop: status changed")).toBeTruthy();
    expect([row.getByText("Bola Ade"), row.getByText("Operations")].length).toBe(2);
    const [first, second] = row.getAllByRole("definition");
    expect(first!.textContent).toBe(REASON); // the reason first, and nothing is cut off
    expect(first!.className).toContain("whitespace-pre-wrap");
    expect(second!.textContent).toBe("suspended");
    expect(row.getByRole("link", { name: "shop-1" }).getAttribute("href")).toBe("/restaurants/shop-1");
  });

  it("writes amounts, rates, yes and no, roles and lists in words", async () => {
    const details = {
      amount_kobo: 550_000, auto_approved: false, reason_code: "customer_unavailable", liability: "restaurant", note: null, from_bps: null, to_bps: 1250, count: 0,
      roles: ["finance_manager", "hub_agent"], ends_at: "2026-12-31T23:30:00Z", assigned_to: "bola", account_last4: "0042",
      skipped: [{ tracking_code: "YCW22222222", reason: "Not found" }, { tracking_code: "YCW33333333", reason: "Delivered" }], departed: [],
    };
    audit.mockResolvedValueOnce([event("e1", { action: "refund.requested", resource_type: "order", resource_id: "o1", details: { ...details, code: "YC-12" } })]);
    await show();
    await screen.findByText("Order: refund requested");
    const said = screen.getAllByRole("term").map((term) => `${term.textContent}${term.nextSibling!.textContent}`);
    expect(said).toEqual([
      "Amount: ₦5,500", "Approved by itself: no", "Reason code: customer unavailable", "Who bears it: The shop", "From: the same as for every shop", "To: 12.5%", "Count: 0",
      "Roles: Finance, Hub", "Ends at: 1 Jan 2027, 12:30 AM", "Assigned to: Bola Ade", "Account ending: 0042",
      "Skipped: tracking code YCW22222222, reason Not found; tracking code YCW33333333, reason Delivered",
    ]);
    expect(screen.getByRole("link", { name: "YC-12" }).getAttribute("href")).toBe("/orders/o1"); // the order by its code
  });

  it("says in words that a part of a refund was given back by hand", async () => {
    audit.mockResolvedValueOnce([event("e1", {
      action: "refund.part_made", resource_type: "refund", resource_id: "rf2", details: { order_id: "o1", amount_kobo: 810_000, part_kobo: 500_000, note: "Ngozi did it", provider_refund_id: "4711" },
    })]);
    await show();
    expect(await screen.findByText("Refund: a part of it was given back by hand, and the rest is sent")).toBeTruthy();
    expect(screen.getAllByRole("term").map((term) => `${term.textContent}${term.nextSibling!.textContent}`)).toEqual([
      "Order id: o1", "Amount: ₦8,100", "Part: ₦5,000", "Note: Ngozi did it", "Number at the payment provider: 4711",
    ]);
  });

  it("says for which days statements were made, as days in Lagos", async () => {
    const made = (id: string, days: string) => event(id, { action: "settlements.generated", resource_type: "settlement", resource_id: days, details: { count: 3 } });
    audit.mockResolvedValueOnce([made("e1", "2026-12-17T23:00:00+00:00..2026-12-24T23:00:00+00:00"), made("e2", "..2026-12-25T23:00:00+00:00")]);
    await show();
    expect(await screen.findByText("18 Dec – 24 Dec")).toBeTruthy();
    expect(screen.getByText("Up to 25 Dec")).toBeTruthy(); // each shop's from where its last one ended
    expect(screen.queryByText(/2026-12-/)).toBeNull();
  });

  it("says in words that the bank sent a payment to a shop or to a rider back", async () => {
    audit.mockResolvedValueOnce([
      event("e1", { action: "settlement.returned", resource_type: "settlement", resource_id: "st1", details: { net_kobo: 900_000, reference: "TRF-1234", note: "The account is closed" } }),
      event("e2", { action: "payout.returned", resource_type: "rider_payout", resource_id: "rp1", details: { amount_kobo: 450_000, reference: "TRF-7788", note: "Wrong number" } }),
    ]);
    await show();
    expect(await screen.findByText("Payout to a shop: the bank sent the money back")).toBeTruthy();
    expect(screen.getByText("Payout to a rider: the bank sent the money back")).toBeTruthy();
    expect(screen.getAllByRole("term").map((term) => `${term.textContent}${term.nextSibling!.textContent}`)).toEqual([
      "Net: ₦9,000", "Reference: TRF-1234", "Note: The account is closed", "Amount: ₦4,500", "Reference: TRF-7788", "Note: Wrong number",
    ]);
  });

  // As the server writes them (services/catalog.py `_changed`, services/menu_tools.py), in the order that its database keeps.
  const said = () => screen.getAllByRole("term").map((term) => `${term.textContent}${term.nextSibling!.textContent}`);
  const shop = (id: string, what: string, details: Record<string, unknown>) => event(id, { action: `restaurant.${what}`, actor_id: "owner-7", actor_roles: ["restaurant_owner"], details });

  it("says what a shop changed: as it is now, and as it was before", async () => {
    const hours = (weekly: Record<string, { open: string; close: string }[]>) => ({ weekly, timezone: "Africa/Lagos", closed_dates: [] });
    const day = [{ open: "08:00", close: "22:00" }];
    audit.mockResolvedValueOnce([
      shop("e1", "menu_item_changed", { now: { price_kobo: 1_900_000 }, item: "Long grain rice", before: { price_kobo: 1_850_000 }, changed: ["price"], price_kobo: 1_900_000, price_before_kobo: 1_850_000 }),
      shop("e2", "settings_changed", {
        now: { description: "", opening_hours: hours({ 0: day, 5: [{ open: "10:00", close: "14:00" }, { open: "18:00", close: "02:00" }] }), min_order_kobo: 200_000, supports_pickup: true, avg_prep_minutes: 25 },
        before: { description: "Smoky party jollof", opening_hours: hours({ 0: day, 6: day }), min_order_kobo: 0, supports_pickup: false, avg_prep_minutes: 20 },
        changed: ["avg_prep_minutes", "description", "min_order", "opening_hours", "supports_pickup"],
      }),
    ]);
    await show();
    expect(await screen.findByText("Shop: menu item changed")).toBeTruthy();
    expect(screen.getAllByText("Shop owner")).toHaveLength(2);
    expect(said()).toEqual([
      "Item: Long grain rice", "Price: ₦19,000 (before: ₦18,500)",
      "Description: nothing (before: Smoky party jollof)",
      "Opening hours, Saturday: 10:00 AM to 2:00 PM; 6:00 PM to 2:00 AM (before: closed)", "Opening hours, Sunday: closed (before: 8:00 AM to 10:00 PM)", // and not the Monday
      "Minimum order: ₦2,000 (before: ₦0)", "Pickup: yes (before: no)", "Average preparation time (minutes): 25 (before: 20)",
    ]);
    expect(screen.queryByText("Show all of it")).toBeNull(); // nothing is left to read there
  });

  it("says what the choices of a menu cost, now and before", async () => {
    const choice = (name: string, price_delta_kobo: number, is_available = true) => ({ id: name.toLowerCase(), name, is_available, sold_out_until: null, price_delta_kobo });
    audit.mockResolvedValueOnce([
      shop("e1", "menu_choices_added", { now: { name: "Extras", choices: [choice("Plantain", 30_000)], max_select: 2, min_select: 0 }, choices_of: "Extras" }),
      shop("e2", "menu_choices_changed", {
        now: { choices: [choice("Plantain", 40_000), choice("Egg", 20_000, false)] }, before: { choices: [choice("Plantain", 30_000)] }, changed: ["choices"], choices_of: "Extras",
      }),
    ]);
    await show();
    await screen.findByText("Shop: menu choices added");
    expect(said()).toEqual([
      "Choices of: Extras", "Name: Extras", "Choices: Plantain ₦300", "They can choose up to: 2", "They must choose: 0",
      "Choices of: Extras", "Choices: Plantain ₦400; Egg ₦200 (sold out) (before: Plantain ₦300)",
    ]);
  });

  it("names the new prices of a spreadsheet, and keeps a long list of them closed until somebody wants to read it", async () => {
    const prices = (many: number) => Array.from({ length: many }, (_, n) => ({ item: `Rice ${n + 1}`, price_kobo: 1_900_000, price_before_kobo: 1_850_000 }));
    const sheet = (id: string, many: number, kept = many) => shop(id, "menu_imported", { prices: prices(kept), items_added: 0, items_changed: many, prices_changed: many });
    audit.mockResolvedValueOnce([sheet("e1", 2), sheet("e2", 6), sheet("e3", 1200, 300)]); // the server keeps the first 300
    await show();
    expect(await screen.findAllByText("Shop: menu changed with a spreadsheet")).toHaveLength(3);
    expect(said()).toEqual([
      "Prices: Rice 1 ₦19,000 (before: ₦18,500); Rice 2 ₦19,000 (before: ₦18,500)", "Items added: 0", "Items changed: 2", "Prices changed: 2",
      "Items added: 0", "Items changed: 6", "Prices changed: 6",
      "Items added: 0", "Items changed: 1200", "Prices changed: 1200",
    ]);
    const [six, many] = screen.getAllByText("Show the new prices").map((summary) => summary.closest("details")!);
    expect([six!.open, many!.open]).toEqual([false, false]);
    expect([...six!.querySelectorAll("li")].map((price) => price.textContent)).toEqual(prices(6).map(({ item }) => `${item} ₦19,000 (before: ₦18,500)`));
    expect(many!.querySelectorAll("li")).toHaveLength(300);
    // Who does not find a price there must not think that it was not changed.
    expect([six, many].map((list) => list!.querySelector("p")?.textContent)).toEqual([undefined, "Only the first 300 of 1200 are on record."]);
    expect(screen.queryByText("Show all of it")).toBeNull();
  });

  it("says what a hub could not send on, however many packages these were", async () => {
    const skipped = Array.from({ length: 6 }, (_, n) => ({ tracking_code: `YCW2222222${n + 2}`, reason: "Not found" }));
    audit.mockResolvedValueOnce([event("e1", { action: "waybills.departed", resource_type: "hub", resource_id: "hub-1", details: { skipped, departed: ["YCW33333333"], trip_reference: "GIGM-7" } })]);
    await show();
    await screen.findByText("Hub: packages sent on");
    expect(said()).toEqual([`Skipped: ${skipped.map((it) => `tracking code ${it.tracking_code}, reason Not found`).join("; ")}`, "Departed: YCW33333333", "Trip: GIGM-7"]);
  });

  it("says who of our team opened a photo of a rider's ID", async () => {
    audit.mockResolvedValueOnce([event("e1", { action: "rider_kyc.document_opened", resource_type: "rider_kyc", resource_id: "rider-3", details: { document: "id_card" } })]);
    await show();
    expect(await screen.findByText("Rider's ID card: document opened")).toBeTruthy();
    expect([within(rows()[0]!).getByText("Bola Ade").textContent, ...said()]).toEqual(["Bola Ade", "Document: id card"]);
  });

  it("keeps whole settings closed until somebody wants to read them", async () => {
    audit.mockResolvedValueOnce([event("e1", {
      action: "config.operations_published", resource_type: "config", resource_id: "operations", details: { from_version: 3, to_version: 4, config: { shops: { accept_minutes: 7 } } },
    })]);
    await show();
    expect(await screen.findByText("Settings: times and rules changed")).toBeTruthy();
    const long = screen.getByText("Show all of it").closest("details")!;
    expect(long.open).toBe(false);
    expect(long.textContent).toContain('"accept_minutes": 7');
    expect(screen.getAllByRole("definition").map((line) => line.textContent)).toEqual(["3", "4"]);
  });

  const settings = (action: string, resource_id: string, details: Record<string, unknown>) =>
    event("e1", { action, resource_type: "config", resource_id, actor_roles: ["super_admin"], details });

  it("says which prices were changed, from what to what", async () => {
    audit.mockResolvedValueOnce([settings("config.pricing_updated", "pricing", {
      from_version: 3, to_version: 4, config: { default_commission_bps: 1250 }, changes: [
        { field: "default_commission_bps", before: 1500, after: 1250 }, { field: "refunds.rules.late_delivery.fees", before: 100, after: 90 },
        { field: "refunds.rules.late_delivery.auto", before: false, after: true }, { field: "zones.lagos-island.surge_bps", before: 10_000, after: 15_000 },
        { field: "parcel.base_by_size_kobo.small", before: 100_000, after: 120_000 }, { field: "delivery.road_factor", before: "1.35", after: "1.4" },
      ],
    })]);
    await show();
    expect(await screen.findByText("Settings: prices changed")).toBeTruthy();
    expect(said()).toEqual([
      "From version: 3", "To version: 4", "Commission from shops: 15% → 12.5%", "Refunds, late delivery, fees: 100% → 90%",
      "Refunds, late delivery, without asking anybody: no → yes", "Zones, lagos island, busy-time factor: 1 → 1.5", "Packages, start, small: ₦1,000 → ₦1,200",
      "Delivery, road factor: 1.35 → 1.4",
    ]);
    expect(screen.getByText("Show 1 more").closest("details")!.textContent).toContain("Delivery, road factor");
    expect(screen.getByText("Show all of it").closest("details")!.textContent).toContain('"default_commission_bps": 1250');
  });

  it("calls the times and rules as their own page does, also one that is newer than this page", async () => {
    audit.mockResolvedValueOnce([settings("config.operations_published", "operations", {
      from_version: 1, to_version: 2, config: { shops: {} }, changes: [
        { field: "riders.no_rider_minutes", before: 10, after: 15 }, { field: "shops.accept_seconds", before: 300, after: 420 },
        { field: "riders.pickup_code", before: false, after: true }, { field: "riders.helmet_check", before: null, after: true },
      ],
    })]);
    await show();
    await screen.findByText("Settings: times and rules changed");
    expect(said().slice(2)).toEqual([
      "Riders: Tell the team when no rider was found for (minutes): 10 → 15", "Shops: Time to answer a new order (minutes): 5 → 7",
      "Riders: Riders need the code from the shop's order card to collect an order: no → yes", "Riders, helmet check: nothing → yes",
    ]);
  });

  it("shows of the points and invitations only what is different, and says when nothing is", async () => {
    const saved = (id: string, changes: unknown[]) => ({ ...settings("growth_config.saved", "growth", { version: 4, points_enabled: true, referee_reward_kobo: 150_000, changes }), id });
    audit.mockResolvedValueOnce([saved("e1", [{ field: "referee_reward_kobo", before: 100_000, after: 150_000 }]), saved("e2", [])]);
    await show();
    await waitFor(() => expect(rows()).toHaveLength(2));
    expect(said()).toEqual(["New customer's gift: ₦1,000 → ₦1,500", "Changes: none"]);
    expect(screen.getAllByText("Show all of it")[0]!.closest("details")!.textContent).toContain('"points_enabled": true');
  });

  it("says what a promo code gives, and what was changed in it", async () => {
    const code = {
      code: "WALKTEST10", kind: "percent", value: 1000, max_discount_kobo: 150_000, target: "subtotal", min_subtotal_kobo: 400_000, description: "10% off the order",
      funded_by: "platform", restaurant_id: null, starts_at: null, ends_at: null, usage_limit: 100, per_customer_limit: 1, used_count: 0, is_active: true, customer_id: null, source: "campaign",
    };
    const saved = (id: string, details: Record<string, unknown>) => event(id, { action: "voucher.saved", resource_type: "voucher", resource_id: "WALKTEST10", details });
    audit.mockResolvedValueOnce([
      saved("e1", code),
      saved("e2", { ...code, value: 2000, usage_limit: null, changes: [
        { field: "value", before: 1000, after: 2000 }, { field: "description", before: "10% off the order", after: "20% off the order" }, { field: "usage_limit", before: 100, after: null },
      ] }),
      saved("e3", { ...code, is_active: false, changes: [{ field: "is_active", before: true, after: false }] }),
    ]);
    await show();
    expect(await screen.findAllByText("Promo code: saved")).toHaveLength(3);
    const gives = (percent: number) => `${percent}% off the order, at most ₦1,500, on orders from ₦4,000`;
    expect(said()).toEqual([
      `Gives: ${gives(10)}`, "Who pays for it: Yummy Chops", "Uses in total: 100", "Uses per customer: 1", "Active: yes",
      `Gives: ${gives(10)} → ${gives(20)}`, "Uses in total: 100 → nothing",
      `Gives: ${gives(10)}`, "Active: yes → no",
    ]);
  });

  it("shows what one person did, and everything about one thing", async () => {
    audit.mockImplementation(async (want) => (want.actor_id === "ada" ? [event("e2", { actor_id: "ada" })] : [event("e1"), event("e2", { actor_id: "ada" })]));
    await show();
    await waitFor(() => expect(rows()).toHaveLength(2));
    expect(within(screen.getByLabelText("Who did it")).getAllByRole("option").map((o) => o.textContent)).toEqual(["Everybody", "You", "Bola Ade", "ada@example.com", "The platform itself"]);
    set("Who did it", "ada");
    await waitFor(() => expect(rows()).toHaveLength(1));
    expect(asked()).toEqual({ ...NOTHING, actor_id: "ada" });
    expect(screen.queryByRole("button", { name: /^Only this person/ })).toBeNull(); // it is that already
    set("From", "2026-12-24");
    await waitFor(() => expect([asked().since, rows().length]).toEqual(["2026-12-23T23:00:00.000Z", 1]));
    fireEvent.click(button("Everything about this: Shop shop-1"));
    await waitFor(() => expect(asked()).toEqual({ ...NOTHING, resource_type: "restaurant", resource_id: "shop-1" }));
    expect(document.activeElement).toBe(screen.getByRole("status")); // the new list, from its beginning
    expect(["From", "Only one order, person or shop"].map((label) => screen.getByLabelText<HTMLInputElement>(label).value)).toEqual(["", "shop-1"]);
    await waitFor(() => expect(rows()).toHaveLength(2));
    fireEvent.click(button("Only this person: Bola Ade"));
    await waitFor(() => expect(asked()).toEqual({ ...NOTHING, actor_id: "bola", resource_type: "restaurant", resource_id: "shop-1" }));
    fireEvent.click(button("Show everything"));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Show everything" })).toBeNull());
  });

  it("finds a kind of thing, and one thing by its id when that is asked for", async () => {
    await show();
    await waitFor(() => expect(rows()).toHaveLength(1));
    set("What it was about", "refund");
    await waitFor(() => expect(asked()).toEqual({ ...NOTHING, resource_type: "refund" }));
    const since = "2026-11-30T23:00:00.000Z";
    set("Only one order, person or shop", " refund-7 ");
    set("From", "2026-12-01"); // what is typed there stays
    await waitFor(() => expect(asked()).toEqual({ ...NOTHING, resource_type: "refund", since })); // not for the id while somebody types it
    fireEvent.click(button("Find"));
    await waitFor(() => expect(asked()).toEqual({ ...NOTHING, resource_type: "refund", resource_id: "refund-7", since }));
    set("What it was about", "order"); // the id was that of a refund
    await waitFor(() => expect(asked()).toEqual({ ...NOTHING, resource_type: "order", since }));
    expect(screen.getByLabelText<HTMLInputElement>("Only one order, person or shop").value).toBe("");
  });

  it("asks the server for the days that were chosen, as days in Lagos and however long ago", async () => {
    audit.mockImplementation(async (want) => (want.until === "2026-01-02T23:00:00.000Z" ? [] : [event("e1"), event("e2")]));
    await show();
    await waitFor(() => expect(summary()).toBe("2 records."));
    set("From", "0002-01-02"); // the year is still being typed
    set("From", "20260-01-02"); // or got a digit too many
    expect([audit.mock.calls.length, rows().length]).toEqual([1, 2]);
    set("From", "2026-01-02");
    await waitFor(() => expect(asked()).toEqual({ ...NOTHING, since: "2026-01-01T23:00:00.000Z" }));
    set("To", "2026-01-02"); // one whole day
    expect(await screen.findByText("No record like this")).toBeTruthy();
    expect(asked()).toEqual({ ...NOTHING, since: "2026-01-01T23:00:00.000Z", until: "2026-01-02T23:00:00.000Z" });
    set("To", "2026-01-01");
    expect(screen.getByRole("alert").textContent).toBe("This day comes before the first one");
    expect([rows().length, screen.queryByText("No record like this"), summary()]).toEqual([0, null, ""]);
    set("From", "");
    await waitFor(() => expect(asked()).toEqual({ ...NOTHING, until: "2026-01-01T23:00:00.000Z" }));
    expect(audit).toHaveBeenCalledTimes(4); // and never for days that end before they begin
  });

  it("says how far back the records go when there are more of them than come at once", async () => {
    const hour = (n: number) => new Date(Date.parse("2026-12-26T11:00:00Z") - n * 36e5).toISOString();
    audit.mockImplementation(async (want) => (want.actor_id ? [event("e1")] : Array.from({ length: 500 }, (_, n) => event(`e${n}`, { occurred_at: hour(n) }))));
    await show();
    await waitFor(() => expect(rows()).toHaveLength(100));
    const back = "They go back to 5 Dec 2026, 5:00 PM. To see older ones, choose";
    expect(summary()).toBe(`500 records. Only the newest 500 can be shown at once. ${back} the days, a person or what it was about.`);
    fireEvent.click(screen.getByText("Show 100 more"));
    expect(rows()).toHaveLength(200);
    set("From", "2026-12-01");
    await waitFor(() => expect(summary()).toBe(`500 records. Only the newest 500 of these days can be shown at once. ${back} fewer days, a person or what it was about.`));
    expect(rows()).toHaveLength(100); // a new list, from its beginning
    set("Who did it", "bola");
    await waitFor(() => expect(summary()).toBe("1 record."));
  });

  it("shows ids and roles to those who may not know the names, and links only to pages they may open", async () => {
    audit.mockResolvedValueOnce([event("e1", { actor_id: "uid-77" }), event("e2", { actor_id: "system", actor_roles: [], resource_type: "order", resource_id: "o1", action: "order.moved" })]);
    await show(["audit:read", "orders:read_all"]); // finance
    expect(await screen.findByText("uid-77")).toBeTruthy();
    expect([team, supportPeople].map((call) => call.mock.calls.length)).toEqual([0, 0]);
    expect(screen.getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual(["/orders/o1"]);
    expect(within(rows()[1]!).getByText("The platform itself")).toBeTruthy();
    fireEvent.click(button("Only this person: uid-77"));
    await waitFor(() => expect(asked()).toEqual({ ...NOTHING, actor_id: "uid-77" }));
    expect(screen.getByLabelText<HTMLSelectElement>("Who did it").value).toBe("uid-77");
  });

  it("has the names of those at the support desk for the one who may only know these", async () => {
    await show(["audit:read", "support:manage"]);
    await waitFor(() => expect(within(rows()[0]!).getByText("Bola A.")).toBeTruthy());
    expect(team).not.toHaveBeenCalled();
  });

  it("shows what a newer server writes, and records without details", async () => {
    audit.mockResolvedValueOnce([
      event("e1", { action: "restaurant_tag.taken_off", resource_type: "restaurant_tag", resource_id: "t1", details: undefined as never, actor_roles: ["restaurant_owner"] }),
      event("e2", { action: "user.roles_set", resource_type: "user", resource_id: "me-1", details: {}, actor_id: "me-1" }),
    ]);
    await show();
    expect(await screen.findByText("Shop tag: taken off")).toBeTruthy();
    expect(screen.getByText("Shop owner")).toBeTruthy();
    expect(within(rows()[1]!).getAllByText("You")).toHaveLength(2); // who did it, and whose account it is
    fireEvent.click(button("Everything about this: Shop tag t1"));
    await waitFor(() => expect(asked()).toEqual({ ...NOTHING, resource_type: "restaurant_tag", resource_id: "t1" }));
    expect(screen.getByLabelText<HTMLSelectElement>("What it was about").value).toBe("restaurant_tag");
  });

  it("can be asked for again when it could not be read", async () => {
    audit.mockRejectedValueOnce(new ApiError(503, "unavailable", "The log is not there"));
    await show();
    expect(await screen.findByText("The log is not there")).toBeTruthy();
    fireEvent.click(button("Try again"));
    expect(await screen.findByText("Shop: status changed")).toBeTruthy();
  });

  it("is read once, and again by itself only while a later look at it fails", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const pass = (seconds: number) => act(async () => { await vi.advanceTimersByTimeAsync(seconds * 1000); });
    const qc = await show();
    expect(await screen.findByText("Shop: status changed")).toBeTruthy();
    await pass(60);
    expect(audit).toHaveBeenCalledTimes(1); // nothing moves while somebody reads
    audit.mockRejectedValueOnce(new ApiError(503, "unavailable", "Not now"));
    await act(() => qc.invalidateQueries({ queryKey: ["audit"] }));
    expect(await screen.findByText("This list can't be checked right now. Trying again…")).toBeTruthy();
    expect(rows()).toHaveLength(1); // what was read stays
    await pass(11);
    expect([screen.queryByText(/Trying again/), audit.mock.calls.length]).toEqual([null, 3]);
    await pass(60);
    expect(audit).toHaveBeenCalledTimes(3);
  });

  it("says when there is nothing yet", async () => {
    audit.mockResolvedValueOnce([]);
    await show();
    expect(await screen.findByText("Nothing on record yet")).toBeTruthy();
  });
});
