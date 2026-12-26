import type { PersonalNotice } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const auth = { user: { uid: "ada" } as { uid: string } | null };
let list: PersonalNotice[] = [];
const me = {
  notifications: vi.fn(async (_app: string) => list),
  unreadNotifications: vi.fn(async (_app: string) => ({ unread: 5 })),
  readNotifications: vi.fn(async (_ids: string[] | undefined, _app: string) => ({ unread: 0 })),
};
const api = { me };
vi.mock("./auth", () => ({ useAuth: () => auth }));
vi.mock("./api", () => ({ useApi: () => api }));

const { noticePath, useNotices, useReadNotices, useSeen, useUnreadNotices } = await import("./notices");

let qc: QueryClient;
const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
/** As the server answered on 25 December 2026. */
const notice = (id: string, change: Partial<PersonalNotice> = {}): PersonalNotice => ({
  id, kind: "order", title: "Delivered", body: "Enjoy your meal from Jollof Junction!", data: { order_id: "o1", status: "delivered" },
  created_at: "2026-12-25T17:46:06.752941Z", read_at: null, ...change,
});

beforeEach(() => {
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  auth.user = { uid: "ada" };
  list = [notice("n1"), notice("n2", { data: { order_id: "o2" } })];
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("the page of a notice", () => {
  it("is what the notice is about, like a tap on the phone's", () => {
    const page = (kind: string, data: Record<string, string> = {}) => noticePath({ kind, data });
    expect(page("order", { order_id: "o1" })).toBe("/orders/o1");
    expect(page("group_order", { group_order_id: "g1" })).toBe("/group/g1");
    expect(page("support", { ticket_id: "t1", role: "customer" })).toBe("/support/t1");
    expect(page("support")).toBe("/support");
    expect(page("plus")).toBe("/plus");
    expect(page("rewards")).toBe("/rewards");
    // News without a page here, and what this page does not know yet, is only shown.
    for (const kind of ["application", "business", "something_new", "order", "group_order"]) expect(page(kind)).toBeNull();
  });
});

describe("how many are new", () => {
  it("is asked for the customer's own news, and only when somebody is signed in", async () => {
    auth.user = null;
    const hook = renderHook(useUnreadNotices, { wrapper });
    expect(hook.result.current).toBe(0);
    expect(me.unreadNotifications).not.toHaveBeenCalled();
    auth.user = { uid: "ada" };
    hook.rerender();
    await waitFor(() => expect(hook.result.current).toBe(5));
    expect(me.unreadNotifications).toHaveBeenCalledWith("customer");
  });

  it("is nothing when it can't be read", async () => {
    me.unreadNotifications.mockRejectedValueOnce(new Error("offline"));
    const hook = renderHook(useUnreadNotices, { wrapper });
    await waitFor(() => expect(qc.getQueryState(["unread-notices"])?.status).toBe("error"));
    expect(hook.result.current).toBe(0);
  });

  it("of one person is never shown to the next one who signs in here", async () => {
    const hook = renderHook(useUnreadNotices, { wrapper });
    await waitFor(() => expect(hook.result.current).toBe(5));
    me.unreadNotifications.mockResolvedValueOnce({ unread: 1 });
    qc.clear(); // what the sign-in does when somebody else comes (lib/auth)
    auth.user = { uid: "bayo" };
    hook.rerender();
    expect(hook.result.current).toBe(0);
    await waitFor(() => expect(hook.result.current).toBe(1));
  });
});

describe("saying that they were read", () => {
  const both = () => renderHook(() => ({ list: useNotices().data, unread: useUnreadNotices(), read: useReadNotices() }), { wrapper });

  it("takes these, or all of them, off the count at once", async () => {
    me.readNotifications.mockResolvedValueOnce({ unread: 4 });
    const hook = both();
    await waitFor(() => expect(hook.result.current.list).toHaveLength(2));
    await act(() => hook.result.current.read(["n1"]));
    expect(me.readNotifications).toHaveBeenCalledWith(["n1"], "customer");
    await waitFor(() => expect(hook.result.current.unread).toBe(4));
    expect(hook.result.current.list!.map((n) => Boolean(n.read_at))).toEqual([true, false]);
    await act(() => hook.result.current.read());
    expect(me.readNotifications).toHaveBeenLastCalledWith(undefined, "customer");
    await waitFor(() => expect(hook.result.current.unread).toBe(0));
    expect(hook.result.current.list!.every((n) => n.read_at)).toBe(true);
    // Nothing asked the server again in between.
    expect([me.notifications.mock.calls.length, me.unreadNotifications.mock.calls.length]).toEqual([1, 1]);
  });

  it("counts more than an older answer that comes later", async () => {
    let late = (_: { unread: number }) => undefined as void;
    me.unreadNotifications.mockImplementationOnce(() => new Promise((done) => { late = done; }));
    const hook = both();
    await waitFor(() => expect(hook.result.current.list).toHaveLength(2));
    await act(() => hook.result.current.read());
    await act(async () => late({ unread: 5 }));
    expect(hook.result.current.unread).toBe(0);
    expect(qc.getQueryData(["unread-notices"])).toEqual({ unread: 0 });
  });

  it("leaves them new when it fails", async () => {
    me.readNotifications.mockRejectedValueOnce(new Error("offline"));
    const hook = both();
    await waitFor(() => expect(hook.result.current.unread).toBe(5));
    await act(() => hook.result.current.read(["n1"]));
    expect(hook.result.current.unread).toBe(5);
    expect(hook.result.current.list!.some((n) => n.read_at)).toBe(false);
  });
});

describe("a page that a notice is about", () => {
  it("reads the news about it, also what comes while it is open, and nothing else", async () => {
    const page = renderHook(({ news }) => useSeen((n) => n.data.order_id === "o1", news), { wrapper, initialProps: { news: "accepted" } });
    await waitFor(() => expect(me.readNotifications).toHaveBeenCalledWith(["n1"], "customer"));
    expect(me.readNotifications).toHaveBeenCalledTimes(1);
    list = [notice("n3"), notice("n1", { read_at: "2026-12-25T18:00:00Z" }), notice("n2", { data: { order_id: "o2" } })];
    page.rerender({ news: "accepted" }); // the page is drawn again, but nothing has happened
    expect(me.notifications).toHaveBeenCalledTimes(1);
    page.rerender({ news: "delivered" });
    await waitFor(() => expect(me.readNotifications).toHaveBeenLastCalledWith(["n3"], "customer"));
    expect(me.readNotifications).toHaveBeenCalledTimes(2);
  });

  it("does not read the list twice when the page itself comes later", async () => {
    const page = renderHook(({ news }) => useSeen(() => false, news), { wrapper, initialProps: { news: undefined as string | undefined } });
    await waitFor(() => expect(qc.getQueryData(["notices"])).toBeTruthy());
    page.rerender({ news: "accepted" });
    expect(me.notifications).toHaveBeenCalledTimes(1);
    page.rerender({ news: "delivered" });
    expect(me.notifications).toHaveBeenCalledTimes(2);
  });

  it("does not ask for ever when the server refuses", async () => {
    me.readNotifications.mockRejectedValue(new Error("offline"));
    const page = renderHook(() => useSeen((n) => n.data.order_id === "o1", "accepted"), { wrapper });
    await waitFor(() => expect(me.readNotifications).toHaveBeenCalledTimes(1));
    page.rerender();
    await act(async () => { await new Promise((later) => setTimeout(later, 50)); });
    expect(me.readNotifications).toHaveBeenCalledTimes(1);
    me.readNotifications.mockResolvedValue({ unread: 0 });
  });
});
