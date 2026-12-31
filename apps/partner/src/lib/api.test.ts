import { createApi } from "@gudmeal/api-client";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("./auth", () => ({ useAuth: vi.fn() }));
vi.mock("./firebase", () => ({ appCheckToken: async () => null }));

const { renewingFetch } = await import("./api");

const refused = () => new Response(JSON.stringify({ error: { code: "unauthenticated", message: "Session revoked; please sign in again" } }), { status: 401 });
const done = () => new Response(JSON.stringify({ id: "o1" }));

/** The site's client in front of a server that gives these answers, one after the other. */
function client(renewToken: () => Promise<string | null>, answers: (() => Response)[], token: string | null = "old") {
  const seen: { token: string | null; body: unknown }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (_url: URL, init: RequestInit) => {
    seen.push({ token: new Headers(init.headers).get("authorization"), body: init.body });
    return answers.shift()!();
  }));
  return { api: createApi({ baseUrl: "http://api.test", getToken: async () => token, fetchImpl: renewingFetch(renewToken) }), seen };
}

afterEach(() => vi.unstubAllGlobals());

describe("a sign-in that the server refuses", () => {
  it("is renewed, and the same request goes out once more", async () => {
    const renew = vi.fn(async () => "new");
    const { api, seen } = client(renew, [refused, done]);
    await expect(api.partner.accept("r-main", "o1", 20)).resolves.toEqual({ id: "o1" });
    expect(seen.map((r) => r.token)).toEqual(["Bearer old", "Bearer new"]);
    expect(seen[1]!.body).toBe(seen[0]!.body);
    expect(renew).toHaveBeenCalledTimes(1);
  });

  it("is not tried a third time", async () => {
    const { api, seen } = client(async () => "new", [refused, refused]);
    await expect(api.partner.orders("r-main")).rejects.toMatchObject({ status: 401, message: "Session revoked; please sign in again" });
    expect(seen).toHaveLength(2);
  });

  it.each([
    ["it has ended", async () => null],
    ["there is no connection to renew it", async () => { throw new Error("offline"); }],
    ["it is the newest one already", async () => "old"],
  ])("stays refused when %s", async (_why, renew) => {
    const { api, seen } = client(renew, [refused]);
    await expect(api.partner.orders("r-main")).rejects.toMatchObject({ status: 401, code: "unauthenticated" });
    expect(seen).toHaveLength(1);
  });

  it("is not what another refusal is about", async () => {
    const renew = vi.fn(async () => "new");
    const no = () => new Response(JSON.stringify({ error: { code: "permission_denied", message: "No" } }), { status: 403 });
    await expect(client(renew, [no]).api.partner.orders("r-main")).rejects.toMatchObject({ status: 403 });
    await expect(client(renew, [refused], null).api.partner.orders("r-main")).rejects.toMatchObject({ status: 401 }); // nobody is signed in
    expect(renew).not.toHaveBeenCalled();
  });
});
