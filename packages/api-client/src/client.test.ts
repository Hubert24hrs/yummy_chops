import { describe, expect, it } from "vitest";
import { ApiError, createApi, formatDayLabel, formatNaira, formatPeriod, formatWhen, idempotentCalls, lagosDay, ORDER_STATUS } from "./index";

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

