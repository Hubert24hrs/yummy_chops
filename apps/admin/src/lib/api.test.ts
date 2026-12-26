import { renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const auth = { getToken: async (): Promise<string | null> => "old", renewToken: vi.fn(async (): Promise<string | null> => "new") };
vi.mock("./auth", () => ({ useAuth: () => auth }));
vi.mock("./firebase", () => ({ appCheckToken: async () => null }));

const { useAgentsApi, useApi } = await import("./api");

const refused = () => new Response(JSON.stringify({ error: { code: "session_revoked", message: "Session revoked; please sign in again" } }), { status: 401 });
const answer = (body: unknown = {}) => () => new Response(JSON.stringify(body));

/** The server gives these answers, one after the other. */
function server(...answers: (() => Response)[]) {
  const seen: { method: string; token: string | null; key: string | null; body: unknown }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (_url: URL, init: RequestInit) => {
    const headers = new Headers(init.headers);
    seen.push({ method: init.method!, token: headers.get("authorization"), key: headers.get("idempotency-key"), body: init.body });
    return answers.shift()!();
  }));
  return seen;
}
const api = () => renderHook(() => useApi()).result.current;

afterEach(() => { vi.unstubAllGlobals(); auth.renewToken.mockClear(); });

describe("a sign-in that the server refuses", () => {
  it("is renewed, and the same request goes out once more: with its key, so that no money moves twice", async () => {
    const seen = server(refused, answer({ recorded: true }));
    await expect(api().admin.carrierPayout("gigm", 50_000, "FT-1", "key-1")).resolves.toEqual({ recorded: true });
    expect(seen.map((r) => r.token)).toEqual(["Bearer old", "Bearer new"]);
    expect(seen.map((r) => r.key)).toEqual(["key-1", "key-1"]);
    expect(seen[1]!.body).toBe(seen[0]!.body);
    expect(auth.renewToken).toHaveBeenCalledTimes(1);
  });

  it("is renewed for a private photo and for the assistant's figures too", async () => {
    const photo = server(refused, () => new Response("photo"));
    expect((await api().admin.orderPhoto("o1")).size).toBe(5);
    expect(photo).toHaveLength(2);
    const figures = server(refused, answer({ runs: 3 }));
    await expect(renderHook(() => useAgentsApi()).result.current.metrics(7)).resolves.toEqual({ runs: 3 });
    expect(figures.map((r) => r.token)).toEqual(["Bearer old", "Bearer new"]);
  });

  it.each([
    ["it has ended", async () => null],
    ["there is no connection to renew it", async () => { throw new Error("offline"); }],
    ["it is the newest one already", async () => "old"],
  ])("stays refused when %s", async (_why, renew) => {
    auth.renewToken.mockImplementationOnce(renew);
    const seen = server(refused);
    await expect(api().admin.alerts()).rejects.toMatchObject({ status: 401, code: "session_revoked" });
    expect(seen).toHaveLength(1);
  });

  it("is not tried a third time, and another refusal is not about the sign-in", async () => {
    const seen = server(refused, refused);
    await expect(api().admin.alerts()).rejects.toMatchObject({ status: 401 });
    expect(seen).toHaveLength(2);
    auth.renewToken.mockClear();
    server(() => new Response(JSON.stringify({ error: { code: "permission_denied", message: "No" } }), { status: 403 }));
    await expect(api().admin.alerts()).rejects.toMatchObject({ status: 403 });
    expect(auth.renewToken).not.toHaveBeenCalled();
  });
});
