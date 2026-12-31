import { describe, expect, it } from "vitest";
import { ApiError, createApi } from "./index";
import type { CustomerRefund, MyTicket, Order, OrderChange, Overview, RefundProposal, Restaurant, SupportTicket, TeamMember } from "./index";

/** Refunds (ADR-0041), requests to our team (ADR-0042), records (ADR-0043), notices and accounts (ADR-0044), finding food
 * (ADR-0045) and what is sold out after the order (ADR-0046): what the websites send and read. */
function server(body: unknown, status = 200) {
  const seen: Request[] = [];
  const fetchImpl = (async (input: URL | RequestInfo, init?: RequestInit) => {
    seen.push(new Request(input as URL, init));
    return new Response(status === 204 ? null : JSON.stringify(body), { status });
  }) as typeof fetch;
  const api = createApi({ baseUrl: "http://api.test", getToken: async () => "tok", fetchImpl });
  const last = () => seen[seen.length - 1]!;
  const call = () => `${last().method} ${last().url.replace("http://api.test", "")}`;
  const sent = async () => JSON.parse(await last().clone().text()) as unknown;
  return { api, call, sent, last, seen };
}

const question = {
  id: "till-3-0001", item_id: "drink-0", name: "Chapman", options: [], quantity: 2, allergies: ["egg"],
  note: "The Chapman mix is finished", state: "waiting", asked_at: "2026-12-25T16:55:38Z", answer_by: "2026-12-25T17:03:38Z",
  answered_at: null, answered_by: null, refund_kobo: 0,
  replacement: { item_id: "jj-moimoi", name: "Moi Moi", quantity: 2, line_total_kobo: 300_000, selection_labels: [] },
  text: "2 × Chapman is sold out at Jollof Junction. They offer 2 × Moi Moi instead.",
  choices: [
    { answer: "accept", refund_kobo: 210_750 }, { answer: "remove", refund_kobo: 526_875 }, { answer: "cancel_order", refund_kobo: 1_772_000 },
  ],
} satisfies OrderChange;

describe("something is sold out after the order", () => {
  it("reports it for a place in the order, takes it back, and answers", async () => {
    const s = server({ id: "o1" });
    await s.api.partner.reportSoldOut("r1", "o1", { id: "till-3-0001", line: 1, item_id: "drink-0", quantity: 2, note: "Finished" });
    expect(s.call()).toBe("POST /v1/partner/restaurants/r1/orders/o1/changes");
    expect(await s.sent()).toEqual({ id: "till-3-0001", line: 1, item_id: "drink-0", quantity: 2, note: "Finished" });
    await s.api.partner.withdrawSoldOut("r1", "o1", "till-3-0001");
    expect(s.call()).toBe("DELETE /v1/partner/restaurants/r1/orders/o1/changes/till-3-0001");
    await s.api.orders.answerChange("o1", "till-3-0001", "remove");
    expect([s.call(), await s.sent()]).toEqual(["POST /v1/orders/o1/changes/till-3-0001", { answer: "remove" }]);
  });

  it("an order has its questions; one from an older server has none", () => {
    const changes = (order: Pick<Order, "changes">) => order.changes ?? [];
    expect(changes({ changes: [question] }).map((c) => c.choices?.length)).toEqual([3]);
    expect(changes({})).toEqual([]);
  });

  it("the team reads what went back for it, by its parts", () => {
    const { choices: _, ...asked } = question;
    const change: OrderChange = {
      ...asked, state: "removed", answered_at: "2026-12-25T17:03:40Z", answered_by: "nobody", line: null, asked_by: "u1", refund_kobo: 526_875,
      refund_parts: { food: 500_000, service: 25_000, vat: 1_875 }, refund_id: null,
    };
    expect(Object.values(change.refund_parts!).reduce((sum, part) => sum + part, 0)).toBe(change.refund_kobo);
  });

  it("an answer that comes too late says so", async () => {
    const s = server({ error: { code: "already_decided", message: "This was decided already.", details: {} } }, 409);
    await expect(s.api.orders.answerChange("o1", "c1", "accept")).rejects.toMatchObject({ status: 409, code: "already_decided" } satisfies Partial<ApiError>);
  });
});

describe("money back", () => {
  it("reads the customer's refunds, and sends a bank account only when it is confirmed", async () => {
    const refund = {
      id: "f1", amount_kobo: 1_772_000, status: "needs_details", destination: "the bank account you paid from", completed_at: null,
      text: "The bank could not tell which account you paid from. Add your bank account, and we send it there.",
      parts: { food: 1_600_000, delivery: 80_000, service: 80_000, vat: 12_000 }, requested_at: "2026-12-25T17:45:46Z",
    } satisfies CustomerRefund;
    const s = server([refund]);
    expect(await s.api.orders.refunds("o1")).toEqual([refund]);
    expect(s.call()).toBe("GET /v1/orders/o1/refunds");
    await s.api.orders.refundBankDetails("o1", "f1", { bank_code: "044", account_number: "0123456789", confirm: false });
    expect([s.call(), await s.sent()]).toEqual([
      "POST /v1/orders/o1/refunds/f1/bank-details", { bank_code: "044", account_number: "0123456789", confirm: false },
    ]);
  });

  it("asks for a proposal with the things it is about, and records what the provider did", async () => {
    const s = server({});
    await s.api.admin.refundProposal("o1", "missing_item", [{ line: 0, quantity: 1 }, { line: 2, quantity: 3 }]);
    expect(decodeURIComponent(s.call())).toBe("GET /v1/admin/orders/o1/refund-proposal?reason_code=missing_item&lines=0:1,2:3");
    await s.api.admin.refundProposal("o1");
    expect(s.call()).toMatch(/refund-proposal(\?lines=)?$/);
    await s.api.admin.refundOutcome("f1", true, "Seen in the dashboard", "RF-1");
    expect(await s.sent()).toEqual({ made: true, note: "Seen in the dashboard", provider_refund_id: "RF-1" });
    await s.api.admin.resolvePayment("p1", "refund", "Too much was paid");
    expect([s.call(), await s.sent()]).toEqual(["POST /v1/admin/payments/p1/resolve", { action: "refund", note: "Too much was paid" }]);
    await s.api.admin.askPaymentBack("p1", "Bought by mistake");
    expect([s.call(), await s.sent()]).toEqual(["POST /v1/admin/payments/p1/refund", { reason: "Bought by mistake" }]);
    await s.api.admin.moneyReport("2026-12-01", "2026-12-25");
    expect(s.call()).toBe("GET /v1/admin/reports/money?from=2026-12-01&to=2026-12-25");
    await s.api.admin.runCheck("2026-12-24");
    expect([s.call(), await s.sent()]).toEqual(["POST /v1/admin/checks", { day: "2026-12-24" }]);
    expect({} as RefundProposal).toBeDefined();
  });
});

describe("requests to our team", () => {
  it("opens one with its things, and does with it what `can` allows", async () => {
    const s = server({ id: "t1", reference: "HELP-6XMF9A" });
    const made: MyTicket = await s.api.support.open({
      category: "missing_item", description: "No drink", order_id: "o1", lines: [{ line: 1, quantity: 1 }],
    });
    expect(made.reference).toBe("HELP-6XMF9A");
    expect(await s.sent()).toEqual({
      channel: "web", category: "missing_item", description: "No drink", order_id: "o1", lines: [{ line: 1, quantity: 1 }],
    });
    await s.api.support.reply("t1", "It was the big one.");
    await s.api.support.addPhoto("t1", "data:image/jpeg;base64,AAAA");
    await s.api.support.escalate("t1", "Nobody answered");
    await s.api.support.reopen("t1", "Still missing");
    await s.api.support.rate("t1", 5);
    expect(s.seen.slice(1).map((r) => r.url.replace("http://api.test/v1/support/tickets/t1/", ""))).toEqual(
      ["reply", "photos", "escalate", "reopen", "rating"],
    );
    await s.api.support.mine("shop");
    expect(s.call()).toBe("GET /v1/support/tickets?role=shop");
  });

  it("the team filters its list, passes one on and reads the figures", async () => {
    const s = server([]);
    await s.api.admin.tickets("escalated");
    expect(s.call()).toBe("GET /v1/admin/support/tickets?status=escalated");
    await s.api.admin.tickets({ overdue: true, assigned_to: "me" });
    expect(s.call()).toBe("GET /v1/admin/support/tickets?overdue=true&assigned_to=me");
    await s.api.admin.tickets({ rider_id: "u1", status: "active" });
    expect(s.call()).toBe("GET /v1/admin/support/tickets?rider_id=u1&status=active");
    await s.api.admin.resolveTicket("t1", { assigned_to: null, note: "Not mine" });
    expect([s.call(), await s.sent()]).toEqual(["PATCH /v1/admin/support/tickets/t1", { assigned_to: null, note: "Not mine" }]);
    await s.api.admin.supportStats(7);
    expect(s.call()).toBe("GET /v1/admin/support/stats?days=7");
  });

  it("one that the order watch opened says by which rule; a person's request has none", () => {
    const rule = (t: Pick<SupportTicket, "rule">) => t.rule ?? null;
    expect([rule({ rule: "delivery_late" }), rule({ rule: null }), rule({})]).toEqual(["delivery_late", null, null]);
  });

  it("the overview counts the late ones; one from an older server does not", () => {
    const late = (o: Pick<Overview, "overdue_tickets">) => o.overdue_tickets ?? 0;
    expect([late({ overdue_tickets: 2 }), late({})]).toEqual([2, 0]);
  });

  it("a shop answers a complaint", async () => {
    const s = server({ id: "t1" });
    await s.api.partner.replyToComplaint("r1", "t1", "We packed it twice, sorry.");
    expect([s.call(), await s.sent()]).toEqual(["POST /v1/partner/restaurants/r1/complaints/t1/reply", { text: "We packed it twice, sorry." }]);
  });
});

describe("shops, stock and people", () => {
  it("reads a shop's record over the days that its score is worked out from, unless others are asked for", async () => {
    const s = server({});
    await s.api.admin.restaurantRecord("r1");
    expect(s.call()).toBe("GET /v1/admin/restaurants/r1/record");
    await s.api.admin.restaurantRecord("r1", 90);
    expect(s.call()).toBe("GET /v1/admin/restaurants/r1/record?days=90");
  });

  it("lists shops with last night's figures; an older server sends only the score", () => {
    const at = "2026-12-25T02:00:00Z";
    const late = (shop: Pick<Restaurant, "reliability">) => shop.reliability?.late_rate ?? null;
    expect([
      late({ reliability: { score: 82, orders: 14, acceptance_rate: 0.9, late_rate: 0.1, correct_rate: 1, at } }), late({ reliability: { score: 82, orders: 14, at } }),
      late({ reliability: null }), late({}),
    ]).toEqual([0.1, null, null, null]);
  });

  it("leaves an order out of its shop's figures for a reason, and counts it again", async () => {
    const s = server({ order_id: "o1", not_counted: { reason: "The street was flooded", by: "u1", by_name: "Tola", at: "2026-12-25T17:45:46Z" } });
    expect((await s.api.admin.excludeFromScore("o1", true, "The street was flooded")).not_counted?.by_name).toBe("Tola");
    expect([s.call(), await s.sent()]).toEqual(["PUT /v1/admin/orders/o1/score-exclusion", { excluded: true, reason: "The street was flooded" }]);
    await s.api.admin.excludeFromScore("o1", false);
    expect(await s.sent()).toEqual({ excluded: false });
  });

  it("stops a shop for a while, sells something out for today, and counts stock", async () => {
    const s = server({});
    await s.api.partner.setAccepting("r1", false, 30);
    expect(await s.sent()).toEqual({ accepting: false, minutes: 30 });
    await s.api.partner.setAvailability("r1", "i1", false, "today");
    expect([s.call(), await s.sent()]).toEqual([
      "PATCH /v1/partner/restaurants/r1/items/i1/availability", { available: false, until: "today" },
    ]);
    await s.api.partner.setChoiceAvailability("r1", "g1", "chicken", false, "today");
    expect(s.call()).toBe("PATCH /v1/partner/restaurants/r1/option-groups/g1/choices/chicken");
    await s.api.partner.setStock("r1", "i1", null);
    expect(await s.sent()).toEqual({ left: null });
  });

  it("finds a customer without putting what was typed into the address, stops one, and sets roles", async () => {
    const s = server({});
    await s.api.admin.searchCustomers("+2348011111111");
    expect([s.call(), await s.sent()]).toEqual(["POST /v1/admin/customers/search", { q: "+2348011111111" }]);
    await s.api.admin.blockCustomer("c1", true, "Asked for the same refund five times");
    expect([s.call(), await s.sent()]).toEqual([
      "PUT /v1/admin/customers/c1/blocked", { blocked: true, reason: "Asked for the same refund five times" },
    ]);
    await s.api.admin.findTeamMember("ada@example.com");
    expect([s.call(), await s.sent()]).toEqual(["POST /v1/admin/team/find", { email: "ada@example.com" }]);
    const roles: TeamMember["roles"] = ["support_agent"];
    await s.api.admin.setTeamRoles("u1", roles);
    expect([s.call(), await s.sent()]).toEqual(["PUT /v1/admin/team/u1", { roles: ["support_agent"] }]);
  });
});

describe("choosing food, and the account", () => {
  it("sends the filters that are set, a price level several times", async () => {
    const s = server([]);
    await s.api.catalog.restaurants({ vertical: "food", min_rating: 4.5, price_level: ["1", "2"], max_minutes: 45, sort: "eta" });
    const q = new URL(s.last().url).searchParams;
    expect([q.getAll("price_level"), q.get("min_rating"), q.get("max_minutes"), q.has("max_km")]).toEqual([["1", "2"], "4.5", "45", false]);
  });

  it("keeps favourites, notices and the cart of an old order", async () => {
    const s = server({ unread: 0 });
    await s.api.me.setFavourite("r1", true);
    expect([s.call(), await s.sent()]).toEqual(["PUT /v1/me/favourites/r1", { favourite: true }]);
    expect(await s.api.me.readNotifications(["n1"])).toEqual({ unread: 0 });
    expect(await s.sent()).toEqual({ ids: ["n1"], app: "customer" });
    await s.api.me.updateProfile({ notices: { email: false } }); // only what changed
    expect([s.call(), await s.sent()]).toEqual(["PATCH /v1/me/profile", { notices: { email: false } }]);
    await s.api.orders.reorderLines("o1");
    expect([s.call(), await s.sent()]).toEqual(["POST /v1/orders/o1/reorder", { cart_only: true }]);
  });
});
