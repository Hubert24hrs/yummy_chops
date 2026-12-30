import { afterEach, describe, expect, it, vi } from "vitest";
import {
  ApiError, createApi, formatDateTime, formatDayLabel, formatNaira, formatPeriod, formatTime, formatWhen, idempotentCalls, lagosDay, ORDER_STATUS,
} from "./index";
import type { AdminOrder, OperationsConfig, Order, OrderEvent, Overview, RiderOrder, Tracking } from "./index";

function mockFetch(status: number, body: unknown, seen: Request[] = []) {
  return (async (input: URL | RequestInfo, init?: RequestInit) => {
    seen.push(new Request(input as URL, init));
    return new Response(body === undefined ? null : JSON.stringify(body), { status });
  }) as typeof fetch;
}

describe("formatNaira", () => {
  it("formats kobo as naira", () => {
    expect(formatNaira(1_000_000)).toBe("₦10,000");
    expect(formatNaira(150_050)).toBe("₦1,500.50");
    expect(formatNaira(-500)).toBe("-₦5");
    expect(formatNaira(null)).toBe("—");
  });
  it("labels chart days day-first, independent of the viewer's timezone", () => {
    expect(formatDayLabel("2026-11-02")).toBe("2 Nov");
    expect(formatDayLabel("2026-01-31T23:30:00Z")).toBe("31 Jan");
    expect(formatDayLabel("not-a-date")).toBe("not-a-date");
  });

  it("statements show their days, not the midnight they end at", () => {
    const at = new Date("2026-12-24T23:30:00Z"); // half past midnight on the 25th in Lagos
    expect([lagosDay(at), lagosDay(at, -1), lagosDay(at, -7)]).toEqual(["2026-12-25", "2026-12-24", "2026-12-18"]);
    expect(formatPeriod("2026-12-17T23:00:00Z", "2026-12-24T23:00:00Z")).toBe("18 Dec – 24 Dec");
    expect(formatPeriod("2026-12-17T23:00:00Z", "2026-12-24T22:59:59Z")).toBe("18 Dec – 24 Dec"); // made before 25 Dec 2026
    expect(formatPeriod("2026-12-23T23:00:00Z", "2026-12-24T23:00:00Z")).toBe("24 Dec");
  });
  it("says the day of a time only when it is not today in Lagos", () => {
    const now = new Date("2026-12-24T22:30:00Z"); // 11:30 pm in Lagos
    expect(formatWhen("2026-12-24T22:55:00Z", now)).toMatch(/^11:55 pm$/i);
    expect(formatWhen("2026-12-24T23:10:00Z", now)).toMatch(/^25 Dec,? 12:10 am$/i); // tomorrow there already
    expect(formatWhen(null)).toBe("—");
  });
  it("writes clock times like the server's texts and the apps do", () => {
    expect(formatTime("2026-12-24T13:20:00Z")).toBe("2:20 PM");
    expect(formatTime("2026-12-23T23:05:00Z")).toBe("12:05 AM");
    expect(formatDateTime("2026-12-24T13:20:00Z")).toMatch(/^24 Dec,? 2:20 PM$/);
    expect([formatTime(null), formatDateTime(undefined)]).toEqual(["—", "—"]);
  });
  it("labels every order status", () => {
    expect(Object.keys(ORDER_STATUS)).toHaveLength(17);
  });
});

describe("createApi", () => {
  it("sends auth, idempotency and query parameters", async () => {
    const seen: Request[] = [];
    const api = createApi({ baseUrl: "http://api.test/", getToken: async () => "tok", fetchImpl: mockFetch(201, { id: "o1" }, seen) });
    await api.orders.create("q1", "key-12345678");
    const req = seen[0]!;
    expect(req.url).toBe("http://api.test/v1/orders");
    expect(req.headers.get("authorization")).toBe("Bearer tok");
    expect(req.headers.get("idempotency-key")).toBe("key-12345678");
    expect(await req.json()).toEqual({ quote_id: "q1", channel: "web" });

    await api.partner.orders("r1", ["submitted_to_restaurant", "preparing"]);
    expect(seen[1]!.url).toBe("http://api.test/v1/partner/restaurants/r1/orders?status=submitted_to_restaurant&status=preparing&limit=100");
  });

  it("does not send tokens to public catalog endpoints", async () => {
    const seen: Request[] = [];
    const api = createApi({ baseUrl: "http://api.test", getToken: async () => "tok", fetchImpl: mockFetch(200, [], seen) });
    await api.catalog.restaurants({ lat: 6.4, lng: 3.4 });
    expect(seen[0]!.headers.get("authorization")).toBeNull();
  });

  it("reads the Discover dish feed publicly, near the chosen area", async () => {
    const seen: Request[] = [];
    const api = createApi({ baseUrl: "http://api.test", getToken: async () => "tok", fetchImpl: mockFetch(200, { city: "lagos", sections: [] }, seen) });
    await api.catalog.discover({ city: "lagos", lat: 6.4281, lng: 3.4219, limit: 8 });
    expect(seen[0]!.url).toBe("http://api.test/v1/discover/dishes?city=lagos&lat=6.4281&lng=3.4219&limit=8");
    expect(seen[0]!.headers.get("authorization")).toBeNull();
  });

  it("maps API errors", async () => {
    const api = createApi({ baseUrl: "http://api.test", fetchImpl: mockFetch(409, { error: { code: "price_changed", message: "Prices changed" } }) });
    await expect(api.orders.get("x")).rejects.toMatchObject({ status: 409, code: "price_changed", message: "Prices changed" });
    await expect(api.orders.get("x")).rejects.toBeInstanceOf(ApiError);
  });

  it("asks for a moment after too many tries, and keeps how long", async () => {
    const limit = { error: { code: "rate_limited", message: "Too many requests; please slow down", details: { retry_after_seconds: 12.4 } } };
    const api = createApi({ baseUrl: "http://api.test", fetchImpl: mockFetch(429, limit) });
    const said = { status: 429, code: "rate_limited", message: "Too many tries. Please wait a moment.", details: { retry_after_seconds: 12.4 } };
    await expect(api.support.rate("t1", 5)).rejects.toMatchObject(said);
    await expect(api.support.photo("t1", 0)).rejects.toMatchObject(said); // also for a photo
  });

  it("turns an answer that is not JSON (an error page from the host) into a plain error", async () => {
    const page = (status: number) => (async () => new Response("<html><body>502 Bad Gateway</body></html>", { status })) as typeof fetch;
    const api = createApi({ baseUrl: "http://api.test", fetchImpl: page(502) });
    const error = await api.orders.get("x").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 502, code: "bad_response", message: "Yummy Chops sent an answer we couldn't read. Please try again in a moment." });
    // The same for a page that says 200 (a Wi-Fi sign-in page, for example): never the parser's own message.
    const portal = createApi({ baseUrl: "http://api.test", fetchImpl: page(200) });
    await expect(portal.orders.get("x")).rejects.toMatchObject({ status: 200, code: "bad_response" });
  });
});

describe("without a connection", () => {
  const lost = { status: 0, code: "network_error", message: "We couldn't reach Yummy Chops. Check your connection and try again." };
  /** A line that is there but carries nothing: the request ends only when it is given up. */
  const silent = vi.fn((_url: unknown, init?: RequestInit) => new Promise<Response>((_, reject) => {
    init?.signal?.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")));
  }));
  const over = silent as unknown as typeof fetch;
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); silent.mockClear(); });

  it("gives up a question that gets no answer, so that a page can say so and ask again", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("window", {});
    const api = createApi({ baseUrl: "http://api.test", fetchImpl: over });
    const ends = vi.fn();
    void api.partner.orders("r1").catch(ends);
    await vi.advanceTimersByTimeAsync(29_000);
    expect(ends).not.toHaveBeenCalled(); // slow is not lost
    await vi.advanceTimersByTimeAsync(1_000);
    expect(ends).toHaveBeenCalledWith(expect.objectContaining(lost));
    await expect(createApi({ baseUrl: "http://api.test", fetchImpl: mockFetch(200, { id: "o1" }) }).orders.get("o1")).resolves.toEqual({ id: "o1" });
    expect(vi.getTimerCount()).toBe(0);
  });

  it("never cuts off a change: nobody could tell whether it was made", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("window", {});
    const ends = vi.fn();
    void createApi({ baseUrl: "http://api.test", fetchImpl: over }).partner.moreTime("r1", "o1", 10).finally(ends);
    await vi.advanceTimersByTimeAsync(600_000);
    expect(silent).toHaveBeenCalledTimes(1);
    expect(ends).not.toHaveBeenCalled();
  });

  it("has no limit of its own on a server, where the parts of a page share a question only without a signal", async () => {
    void createApi({ baseUrl: "http://api.test", fetchImpl: over }).catalog.publicConfig();
    await vi.waitFor(() => expect(silent).toHaveBeenCalled());
    expect(silent.mock.calls[0]![1]!.signal).toBeUndefined();
  });

  it("says the same when the sign-in could not be renewed, or when the answer breaks off", async () => {
    const renewing = (code: string) => createApi({
      baseUrl: "http://api.test", fetchImpl: mockFetch(200, {}),
      getToken: async () => { throw Object.assign(new Error(`Firebase: Error (${code}).`), { code }); },
    });
    await expect(renewing("auth/network-request-failed").orders.get("o1")).rejects.toMatchObject(lost);
    await expect(renewing("auth/network-request-failed").admin.riderKycDocument("u1", "id")).rejects.toMatchObject(lost);
    await expect(renewing("auth/user-disabled").orders.get("o1")).rejects.toMatchObject({ code: "auth/user-disabled" });
    const broken = (async () => new Response(new ReadableStream({ start: (body) => body.error(new TypeError("network error")) }))) as typeof fetch;
    await expect(createApi({ baseUrl: "http://api.test", fetchImpl: broken }).orders.get("o1")).rejects.toMatchObject(lost);
  });
});

describe("idempotentCalls", () => {
  const refused = new ApiError(409, "quote_expired", "Your price quote expired");
  /** Calls `send` and gives back the key it used, whatever the outcome. */
  async function keyOf(send: ReturnType<typeof idempotentCalls>, body: unknown, outcome: "ok" | ApiError | Error = "ok") {
    let used = "";
    await send(body, async (key) => {
      used = key;
      if (outcome !== "ok") throw outcome;
      return "done";
    }).catch(() => undefined);
    return used;
  }

  it("keeps the key for the same request after a network error, a server failure or an unreadable answer", async () => {
    const send = idempotentCalls("order");
    const first = await keyOf(send, { quote: "q1" }, new ApiError(0, "network_error", "offline"));
    expect(first).toMatch(/^order-[a-z0-9]{8,}$/);
    expect(await keyOf(send, { quote: "q1" }, new ApiError(503, "error", "down"))).toBe(first);
    expect(await keyOf(send, { quote: "q1" }, new ApiError(502, "bad_response", "unreadable"))).toBe(first);
    expect(await keyOf(send, { quote: "q1" }, new Error("the page broke before the answer was read"))).toBe(first);
    expect(await keyOf(send, { quote: "q1" })).toBe(first); // the retry that gets through still uses it
  });

  it("keeps the key while the first try is still being worked on, or when a try was not looked at", async () => {
    const send = idempotentCalls("payout");
    const first = await keyOf(send, { kobo: 100_000 }, new ApiError(0, "network_error", "offline"));
    const still = new ApiError(409, "conflict", "A request with this Idempotency-Key is still being processed");
    expect(await keyOf(send, { kobo: 100_000 }, still)).toBe(first);
    expect(await keyOf(send, { kobo: 100_000 }, new ApiError(429, "rate_limited", "Too many tries"))).toBe(first);
    expect(await keyOf(send, { kobo: 100_000 }, new ApiError(401, "unauthenticated", "Sign in again"))).toBe(first);
    expect(await keyOf(send, { kobo: 100_000 })).toBe(first); // and gets the answer of the first one
  });

  it("uses a new key after the API refused the request (4xx), so the refusal is not repeated", async () => {
    const send = idempotentCalls("order");
    const first = await keyOf(send, { quote: "q1" }, refused);
    const second = await keyOf(send, { quote: "q1" });
    expect(second).not.toBe(first);
  });

  it("uses a new key when the request body changes, even after a network error", async () => {
    const send = idempotentCalls("payout");
    const first = await keyOf(send, { kobo: 100_000 }, new ApiError(0, "network_error", "offline"));
    const second = await keyOf(send, { kobo: 200_000 }, new ApiError(0, "network_error", "offline"));
    expect(second).not.toBe(first);
    expect(await keyOf(send, { kobo: 200_000 })).toBe(second);
  });

  it("uses a new key after a request that went through: doing the same thing again is a new request", async () => {
    const send = idempotentCalls("redeem");
    const first = await keyOf(send, { points: 500 });
    expect(await keyOf(send, { points: 500 })).not.toBe(first);
  });

  it("gives back the answer and passes errors on", async () => {
    const send = idempotentCalls();
    await expect(send({ a: 1 }, async () => 42)).resolves.toBe(42);
    await expect(send({ a: 1 }, async () => { throw refused; })).rejects.toBe(refused);
  });
});

describe("payment calls", () => {
  it("starts one payment for an order or for a whole cart, without naming a way to pay", async () => {
    const seen: Request[] = [];
    const api = createApi({ baseUrl: "http://api.test", getToken: async () => "tok", fetchImpl: mockFetch(200, {}, seen) });
    await api.orders.checkout("o1", "pay-key-00001");
    await api.orders.checkoutMany(["o1", "o2"], "pay-key-00002");
    const [one, several] = seen;
    expect([one!.url, one!.headers.get("idempotency-key"), await one!.json()]).toEqual(["http://api.test/v1/orders/o1/checkout", "pay-key-00001", {}]);
    expect([several!.url, several!.headers.get("idempotency-key"), await several!.json()])
      .toEqual(["http://api.test/v1/checkouts", "pay-key-00002", { order_ids: ["o1", "o2"] }]);
  });

  it("reads what transport companies are owed and records a payout with its key", async () => {
    const seen: Request[] = [];
    const api = createApi({ baseUrl: "http://api.test", getToken: async () => "tok", fetchImpl: mockFetch(200, {}, seen) });
    await api.admin.carrierBalances();
    await api.admin.carrierPayout("car1", 500_000, "TRF-0001", "carrier-key-01");
    const [balances, payout] = seen;
    expect([balances!.method, balances!.url]).toEqual(["GET", "http://api.test/v1/admin/carriers/balances"]);
    expect([payout!.url, payout!.headers.get("idempotency-key"), await payout!.json()])
      .toEqual(["http://api.test/v1/admin/carriers/car1/payouts", "carrier-key-01", { amount_kobo: 500_000, bank_reference: "TRF-0001" }]);
  });
});

describe("reliable orders (ADR-0040)", () => {
  /** Calls `send` and gives back what went over the wire. */
  async function sent(send: (api: ReturnType<typeof createApi>) => Promise<unknown>, answer: unknown = {}) {
    const seen: Request[] = [];
    await send(createApi({ baseUrl: "http://api.test", getToken: async () => "tok", fetchImpl: mockFetch(200, answer, seen) }));
    const text = await seen[0]!.text();
    return [`${seen[0]!.method} ${seen[0]!.url.replace("http://api.test", "")}`, text ? JSON.parse(text) : undefined];
  }

  it("sends what a customer can do with an order that is on its way", async () => {
    expect(await sent((api) => api.orders.updateInstructions("o1", { instructions: "Blue gate, call when you are there" })))
      .toEqual(["PATCH /v1/orders/o1/instructions", { instructions: "Blue gate, call when you are there" }]);
    // An empty text clears the instructions, so it has to be sent; what was not changed is left out.
    expect(await sent((api) => api.orders.updateInstructions("o1", { instructions: "", contact_phone: undefined })))
      .toEqual(["PATCH /v1/orders/o1/instructions", { instructions: "" }]);
    expect(await sent((api) => api.orders.dispute("o1", "Nobody came"))).toEqual(["POST /v1/orders/o1/dispute", { reason: "Nobody came" }]);
    expect(await sent((api) => api.orders.cancel("o1"))).toEqual(["POST /v1/orders/o1/cancel", {}]);
  });

  it("asks which order was made from a price, when the answer to ordering got lost", async () => {
    expect(await sent((api) => api.orders.getQuote("q1"))).toEqual(["GET /v1/quotes/q1", undefined]);
  });

  it("sends more time, ticked lines and what is sold out for a shop", async () => {
    const path = "/v1/partner/restaurants/r1/orders/o1";
    expect(await sent((api) => api.partner.moreTime("r1", "o1", 15))).toEqual([`POST ${path}/more-time`, { minutes: 15 }]);
    expect(await sent((api) => api.partner.moreTime("r1", "o1", 15, "2026-12-25T13:40:00+00:00")))
      .toEqual([`POST ${path}/more-time`, { minutes: 15, ready_by: "2026-12-25T13:40:00+00:00" }]);
    expect(await sent((api) => api.partner.ready("r1", "o1", [0, 2]))).toEqual([`POST ${path}/ready`, { checked_lines: [0, 2] }]);
    expect(await sent((api) => api.partner.ready("r1", "o1"))).toEqual([`POST ${path}/ready`, {}]);
    expect(await sent((api) => api.partner.reject("r1", "o1", "No more rice", ["it1"])))
      .toEqual([`POST ${path}/reject`, { reason: "No more rice", sold_out_item_ids: ["it1"] }]);
    expect(await sent((api) => api.partner.reject("r1", "o1", "The kitchen is closed")))
      .toEqual([`POST ${path}/reject`, { reason: "The kitchen is closed" }]);
  });

  it("sends where a rider is and what is in the way", async () => {
    expect(await sent((api) => api.rider.arrived("o1", "shop"))).toEqual(["POST /v1/rider/deliveries/o1/arrived", { where: "shop" }]);
    expect(await sent((api) => api.rider.report("o1", "customer_unreachable")))
      .toEqual(["POST /v1/rider/deliveries/o1/report", { kind: "customer_unreachable" }]);
    expect(await sent((api) => api.rider.report("o1", "wrong_address", "It is a school")))
      .toEqual(["POST /v1/rider/deliveries/o1/report", { kind: "wrong_address", note: "It is a school" }]);
  });

  it("sends what the team does about alerts, riders and orders", async () => {
    expect(await sent((api) => api.admin.alerts())).toEqual(["GET /v1/admin/alerts", undefined]);
    expect(await sent((api) => api.admin.updateAlert("watch-no_rider-o1", { status: "in_progress" })))
      .toEqual(["POST /v1/admin/alerts/watch-no_rider-o1", { status: "in_progress" }]);
    expect(await sent((api) => api.admin.updateAlert("a1", { note: "Called the shop" }))).toEqual(["POST /v1/admin/alerts/a1", { note: "Called the shop" }]);
    const incident = { title: "Flood on Admiralty Way", description: "Riders can't get through", priority: "high" as const };
    expect(await sent((api) => api.admin.openIncident(incident))).toEqual(["POST /v1/admin/incidents", incident]);
    expect(await sent((api) => api.admin.unassignRider("o1", "The bike broke down")))
      .toEqual(["POST /v1/admin/orders/o1/unassign-rider", { reason: "The bike broke down" }]);
    expect(await sent((api) => api.admin.assignRider("o1", "rider-1"))).toEqual(["POST /v1/admin/orders/o1/assign-rider", { rider_uid: "rider-1" }]);
    expect(await sent((api) => api.admin.assignRider("o1", "rider-1", "They are at the shop", true)))
      .toEqual(["POST /v1/admin/orders/o1/assign-rider", { rider_uid: "rider-1", reason: "They are at the shop", override: true }]);
    const move = { to: "delivered" as const, reason: "The rider's phone is empty", confirmation: { kind: "called_customer" as const, note: "They have it" } };
    expect(await sent((api) => api.admin.transition("o1", move))).toEqual(["POST /v1/admin/orders/o1/transition", move]);
  });

  it("approves a refund with a number only when it was made at the payment provider already: then nothing is sent", async () => {
    const path = "POST /v1/admin/refunds/rf1/decision";
    expect(await sent((api) => api.admin.decideRefund("rf1", true, "Seen"))).toEqual([path, { approve: true, note: "Seen" }]);
    expect(await sent((api) => api.admin.decideRefund("rf1", true, undefined, "4711"))).toEqual([path, { approve: true, provider_refund_id: "4711" }]);
  });

  it("asks for the audit log only with what was chosen", async () => {
    expect(await sent((api) => api.admin.audit())).toEqual(["GET /v1/admin/audit", undefined]);
    expect(await sent((api) => api.admin.audit({ actor_id: "ada", resource_type: "", until: "", limit: 500 }))).toEqual(["GET /v1/admin/audit?actor_id=ada&limit=500", undefined]);
    expect(await sent((api) => api.admin.audit({ since: "2026-12-25T00:00:00+01:00" }))).toEqual(["GET /v1/admin/audit?since=2026-12-25T00%3A00%3A00%2B01%3A00", undefined]);
  });

  it("saves the operations settings as they were loaded, without the defaults", async () => {
    const limits = {
      shops: {
        accept_seconds: 480, accept_alert_percent: 50, prep_late_minutes: 10, more_time_max_minutes: 60, rejections_per_day: 3, late_orders_per_week: 5,
      },
      riders: {
        call_lead_minutes: 15, pickup_needs_ready: true, pickup_code: false, no_rider_minutes: 10, to_shop_minutes: 25,
        release_after_minutes: 10, release_automatically: true, silent_minutes: 10, dropped_jobs_per_week: 3,
      },
      delivery: { late_minutes: 15, tell_customer_minutes: 10, almost_there_minutes: 3, no_rider_choice_minutes: 30 },
      cancellations: { free_minutes_after_accept: 0, dispute_hours: 48 },
    };
    // A section that a newer server has and this page doesn't know has to come back unchanged.
    const newer = { weather: { storm_minutes: 30 } };
    const document = { ...limits, ...newer, version: 4, shops: { ...limits.shops, accept_seconds: null } };
    const cfg: OperationsConfig = { ...document, defaults: limits };
    expect(await sent((api) => api.admin.operationsConfig(), cfg)).toEqual(["GET /v1/admin/config/operations", undefined]);
    expect(await sent((api) => api.admin.saveOperationsConfig(cfg), cfg)).toEqual(["PUT /v1/admin/config/operations", document]);
    expect(cfg.defaults).toBe(limits); // the page still has them
  });

  it("gives the reasons why a rider does not fit, and says when somebody else saved the settings", async () => {
    const refusing = (code: string, message: string, details?: unknown) =>
      createApi({ baseUrl: "http://api.test", fetchImpl: mockFetch(409, { error: { code, message, details } }) });
    const unfit = refusing("rider_not_suitable", "This rider does not fit this order", { problems: ["They are offline"] });
    await expect(unfit.admin.assignRider("o1", "rider-1")).rejects
      .toMatchObject({ status: 409, code: "rider_not_suitable", details: { problems: ["They are offline"] } });
    const saved = refusing("version_conflict", "Someone else changed these settings. Load them again.");
    await expect(saved.admin.saveOperationsConfig({} as OperationsConfig)).rejects
      .toMatchObject({ code: "version_conflict", message: "Someone else changed these settings. Load them again." });
  });

  it("reads an order, its history and its map from before this version as well as the new ones", async () => {
    // `satisfies` is the test here: the type check refuses a field that an old answer does not have, or a new one that is unknown.
    const old = {
      id: "o1", short_code: "ABC123", customer_id: "c1", customer_name: "Ada", restaurant_id: "r1", restaurant_name: "Jollof Junction",
      restaurant_address: "Lekki", restaurant_location: { lat: 6.44, lng: 3.47 }, status: "preparing", fulfillment: "delivery", lines: [],
      breakdown: {
        subtotal_kobo: 650_000, delivery_fee_kobo: 80_000, service_fee_kobo: 32_500, small_order_fee_kobo: 0, vat_kobo: 8_438,
        discount_kobo: 0, total_kobo: 770_938, discount_funded_by: null, voucher_code: null,
      },
      delivery_address: null, distance_km: 1.5, scheduled_for: null, payment: { provider: "paystack", reference: "YC-1", status: "paid", paid_at: null },
      rider_id: null, rider_name: null, prep_minutes: 20, estimated_delivery_at: null, accepted_at: null, ready_at: null, picked_up_at: null,
      delivered_at: null, completed_at: null, cancelled_at: null, cancellation_reason: null, refund_total_kobo: 0, reviewed: false, channel: "web",
      created_at: "2026-12-24T12:00:00Z", updated_at: "2026-12-24T12:00:00Z", progress: { step: 2, total_steps: 5, label: "Preparing your food" },
      audience: "customer",
    } satisfies Order;
    const { cancellation_reason: _internal, ...rest } = old; // no longer in the customer's answer
    const fresh = {
      ...rest, actions: { cancel: true, not_received: false }, cancel_note: "Free until the restaurant accepts.", cancellation: null,
      rider: { name: null, phone: null, vehicle: null }, late: true, promised_delivery_at: "2026-12-24T13:05:00Z",
      waiting: { kind: "rider", since: "2026-12-24T12:20:00Z", text: "We are still looking for a rider." },
    } satisfies Order;
    const orders: Order[] = await createApi({ baseUrl: "http://api.test", fetchImpl: mockFetch(200, [old, fresh]) }).orders.list();
    expect(orders).toEqual([old, fresh]);
    expect(orders.map((o) => o.actions?.cancel ?? false)).toEqual([false, true]); // without `actions` there is no button

    const history = [
      { id: "e1", order_id: "o1", from_status: null, to_status: "paid", actor_type: "system", actor_id: "system", reason: null, at: "2026-12-24T12:00:00Z", metadata: {} },
      { id: "e2", order_id: "o1", from_status: "preparing", to_status: "preparing", actor_type: "restaurant", reason: null, at: "2026-12-24T12:15:00Z",
        kind: "note", text: "The restaurant needs more time" },
    ] satisfies OrderEvent[];
    const map = {
      order_id: "o1", status: "preparing", rider_name: "Tunde", rider_location: null, eta_minutes: null, updated_at: null, estimated_delivery_at: null,
    } satisfies Tracking;
    const team = { order: fresh, events: history } satisfies AdminOrder; // no `moves`, `offers`, `alerts` or `notices` yet
    expect([team.events[1]!.text, map.rider_name]).toEqual(["The restaurant needs more time", "Tunde"]);
  });

  it("knows what a rider's delivery and the overview's numbers look like", () => {
    const job = {
      id: "o1", short_code: "ABC123", vertical: "food", status: "rider_assigned", progress: { step: 3, total_steps: 5, label: "Rider is collecting your order" },
      fulfillment: "delivery", restaurant_name: "Jollof Junction", restaurant_address: "Lekki", restaurant_location: { lat: 6.44, lng: 3.47 },
      trip_id: null, customer_name: "Ada", delivery_address: null, items: [{ name: "Jollof rice", quantity: 2 }], rider_pay_kobo: 90_000,
      leg_kind: null, hub_handover: false, ready: false, ready_by: "2026-12-24T12:40:00Z", ready_at: null, arrived_at_shop_at: "2026-12-24T12:35:00Z",
      picked_up_at: null, arrived_at_door_at: null, can_hand_back: true, pickup_code_required: false, estimated_delivery_at: null, parcel: null,
      audience: "rider",
    } satisfies RiderOrder;
    const averages: Overview["averages_today"] = { accept_minutes: 1.5, prep_minutes: null, find_rider_minutes: null, delivery_minutes: 41 };
    const counts: Overview["alert_counts"] = {}; // staff who may not see alerts
    expect([job.can_hand_back, averages.prep_minutes, counts.urgent ?? 0]).toEqual([true, null, 0]);
  });
});

describe("rider KYC calls", () => {
  it("sends the kind of ID, one photo of it and the team's decision", async () => {
    const seen: Request[] = [];
    const api = createApi({ baseUrl: "http://api.test", getToken: async () => "tok", fetchImpl: mockFetch(200, {}, seen) });
    await api.riderKyc.update({ id_type: "national_id" });
    await api.riderKyc.upload("data:image/jpeg;base64,AAAA");
    await api.riderKyc.submit();
    await api.admin.decideRiderKyc("rider-1", { approve: false, note: "The photo is blurred" });
    expect(seen.map((r) => `${r.method} ${r.url}`)).toEqual([
      "PUT http://api.test/v1/rider/kyc", "POST http://api.test/v1/rider/kyc/documents/id_card",
      "POST http://api.test/v1/rider/kyc/submit", "POST http://api.test/v1/admin/rider-kyc/rider-1/decision",
    ]);
    expect(await seen[0]!.json()).toEqual({ id_type: "national_id" });
    expect(await seen[1]!.json()).toEqual({ data: "data:image/jpeg;base64,AAAA" });
    expect(await seen[3]!.json()).toEqual({ approve: false, note: "The photo is blurred" });
  });
});

describe("growth calls", () => {
  it("sends Plus, rewards and group-order requests with idempotency keys where money moves", async () => {
    const seen: Request[] = [];
    const api = createApi({ baseUrl: "http://api.test", getToken: async () => "tok", fetchImpl: mockFetch(200, {}, seen) });
    await api.plus.subscribe("plus-key-0001");
    await api.rewards.redeem(500, "redeem-key-01");
    await api.groups.join("ab3k7p");
    await api.groups.pay("g1", "pay-key-00001", { cover_rest: true });
    await api.groups.removeMember("g1", "cust-2");
    const [plus, redeem, join, pay, remove] = seen;
    expect(plus!.headers.get("idempotency-key")).toBe("plus-key-0001");
    expect(await plus!.json()).toEqual({});
    expect([redeem!.url, await redeem!.json()]).toEqual(["http://api.test/v1/rewards/redeem", { points: 500 }]);
    expect(join!.url).toBe("http://api.test/v1/group-orders/join");
    expect(await pay!.json()).toEqual({ cover_rest: true });
    expect(pay!.headers.get("idempotency-key")).toBe("pay-key-00001");
    expect([remove!.method, remove!.url]).toEqual(["DELETE", "http://api.test/v1/group-orders/g1/members/cust-2"]);
  });
});

