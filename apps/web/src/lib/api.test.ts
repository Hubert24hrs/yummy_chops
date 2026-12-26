import { createApi } from "@gudmeal/api-client";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("./auth", () => ({ useAuth: vi.fn() }));
vi.mock("./firebase", () => ({ appCheckToken: async () => null }));

const { renewingFetch } = await import("./api");

const refused = () => new Response(JSON.stringify({ error: { code: "unauthenticated", message: "Your sign-in is not valid any more" } }), { status: 401 });
const order = () => new Response(JSON.stringify({ id: "o1" }));

/** The website's client in front of a server that gives these answers, one after the other. */
function client(renewToken: (() => Promise<string | null>) | undefined, answers: (() => Response)[], token: string | null = "old") {
  const seen: { method: string; token: string | null; key: string | null; body: unknown }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (_url: URL, init: RequestInit) => {
    const headers = new Headers(init.headers);
    seen.push({ method: init.method!, token: headers.get("authorization"), key: headers.get("idempotency-key"), body: init.body });
    return answers.shift()!();
  }));
  return { api: createApi({ baseUrl: "http://api.test", getToken: async () => token, fetchImpl: renewingFetch(renewToken) }), seen };
}

afterEach(() => vi.unstubAllGlobals());

describe("a sign-in that the server refuses", () => {
  it("is renewed, and the same request goes out once more: with its key, so that nothing happens twice", async () => {
    const renew = vi.fn(async () => "new");
    const { api, seen } = client(renew, [refused, order]);
    await expect(api.orders.create("q1", "key-1")).resolves.toEqual({ id: "o1" });
    expect(seen.map((r) => r.token)).toEqual(["Bearer old", "Bearer new"]);
    expect(seen.map((r) => r.key)).toEqual(["key-1", "key-1"]);
    expect(seen[1]!.body).toBe(seen[0]!.body);
    expect(renew).toHaveBeenCalledTimes(1);
  });

  it("is renewed for a private photo too", async () => {
    const { api, seen } = client(async () => "new", [refused, () => new Response("photo")]);
    expect((await api.support.photo("t1", 0)).size).toBe(5);
    expect(seen).toHaveLength(2);
  });

  it("is not tried a third time", async () => {
    const { api, seen } = client(async () => "new", [refused, refused]);
    await expect(api.orders.get("o1")).rejects.toMatchObject({ status: 401, message: "Your sign-in is not valid any more" });
    expect(seen).toHaveLength(2);
  });

  it.each([
    ["it has ended", async () => null],
    ["there is no connection to renew it", async () => { throw new Error("offline"); }],
    ["it is the newest one already", async () => "old"],
  ])("stays refused when %s", async (_why, renew) => {
    const { api, seen } = client(renew, [refused]);
    await expect(api.orders.get("o1")).rejects.toMatchObject({ status: 401, code: "unauthenticated" });
    expect(seen).toHaveLength(1);
  });

  it("is nobody's when nobody is signed in, and another refusal is not about the sign-in", async () => {
    const renew = vi.fn(async () => "new");
    await expect(client(renew, [refused], null).api.orders.get("o1")).rejects.toMatchObject({ status: 401 });
    const no = () => new Response(JSON.stringify({ error: { code: "permission_denied", message: "No" } }), { status: 403 });
    await expect(client(renew, [no]).api.orders.get("o1")).rejects.toMatchObject({ status: 403 });
    expect(renew).not.toHaveBeenCalled();
  });
});
