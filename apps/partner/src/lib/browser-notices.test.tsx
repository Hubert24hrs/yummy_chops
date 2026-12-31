import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { ApiError } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { noticePath } from "./notices";

configure({ asyncUtilTimeout: 4_000 });

/** Nothing here talks to Google: whether notices arrive has to be tried with a real key. */
const google = {
  isSupported: vi.fn(async () => true),
  getMessaging: vi.fn((_app: string) => "messaging"),
  getToken: vi.fn(async (_messaging: string, _options: object) => "address-1"),
};
const api = { me: { registerDevice: vi.fn(async (_address: string) => undefined), forgetDevice: vi.fn(async (_address: string) => undefined) } };
const signedOut = vi.fn(async () => undefined);
const goTo = vi.fn();
const goInstead = vi.fn();
let session: { user: object | null; loading: boolean };
vi.mock("firebase/messaging", () => google);
vi.mock("./firebase", () => ({ firebaseApp: () => "the app" }));
vi.mock("./api", () => ({ useApi: () => api }));
vi.mock("./auth", () => ({ useAuth: () => ({ ...session, signOut: signedOut }) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: goTo, replace: goInstead }) }));

const { useNoticePresses, useSignOut } = await import("./browser-notices");
const { BrowserNotices } = await import("@/components/browser-notices");
const { Gate } = await import("@/components/gate");

const registration = { unregister: vi.fn(async () => true) };
const container = Object.assign(new EventTarget(), {
  register: vi.fn(async (_file: string) => registration), ready: Promise.resolve(registration), getRegistration: vi.fn(async () => registration),
});
let allowed: NotificationPermission;
let answer: NotificationPermission;
const kept = () => window.localStorage.getItem("gudmeal.partner-notices.v1");

function Site() {
  const signOut = useSignOut();
  useNoticePresses();
  return <><BrowserNotices /><button disabled={signOut.isPending} onClick={() => signOut.run()}>Sign out</button></>;
}
const show = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><Site /></QueryClientProvider>);
const theSwitch = () => screen.findByRole("switch", { name: "Tell me on this computer when an order comes in" }) as Promise<HTMLInputElement>;
const pressSignOut = () => fireEvent.click(screen.getByRole("button", { name: "Sign out" }));

beforeEach(() => {
  session = { user: { uid: "u1" }, loading: false };
  allowed = "default";
  answer = "granted";
  vi.stubEnv("NEXT_PUBLIC_FIREBASE_VAPID_KEY", "public-key");
  vi.stubGlobal("Notification", { get permission() { return allowed; }, requestPermission: vi.fn(async () => (allowed = answer)) });
  Object.defineProperty(navigator, "serviceWorker", { value: container, configurable: true });
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.clearAllMocks();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

describe("the switch for notices on this computer", () => {
  it("is not there without the key, or in a browser that can't show any", async () => {
    vi.stubEnv("NEXT_PUBLIC_FIREBASE_VAPID_KEY", "");
    show();
    await act(async () => { await new Promise((r) => setTimeout(r, 50)); });
    expect(screen.queryByRole("switch")).toBeNull();
    expect(google.isSupported).not.toHaveBeenCalled(); // nothing of Google's is even loaded
    cleanup();
    vi.stubEnv("NEXT_PUBLIC_FIREBASE_VAPID_KEY", "public-key");
    google.isSupported.mockResolvedValueOnce(false);
    show();
    await waitFor(() => expect(google.isSupported).toHaveBeenCalled());
    await act(async () => undefined);
    expect(screen.queryByRole("switch")).toBeNull();
  });

  it("asks the browser within the press, and tells our server where to reach it, once", async () => {
    show();
    const toggle = await theSwitch();
    expect(toggle.checked).toBe(false);
    expect(Notification.requestPermission).not.toHaveBeenCalled(); // nobody is asked before they want it
    fireEvent.click(toggle);
    expect(Notification.requestPermission).toHaveBeenCalledTimes(1); // at once: later the browser no longer lets it ask
    fireEvent.click(toggle);
    await waitFor(() => expect(kept()).toBe("address-1"));
    await waitFor(() => expect(toggle.checked).toBe(true));
    expect(container.register.mock.calls).toEqual([["/notices-sw.js"]]);
    expect(google.getToken.mock.calls).toEqual([["messaging", { vapidKey: "public-key", serviceWorkerRegistration: registration }]]);
    expect(api.me.registerDevice.mock.calls).toEqual([["address-1"]]);
  });

  it("says what to do when the browser does not allow it", async () => {
    answer = "denied";
    show();
    const toggle = await theSwitch();
    fireEvent.click(toggle);
    expect((await screen.findByRole("alert")).textContent)
      .toBe("Your browser does not let this site show notices. Allow it in the browser's settings for this site, then switch this on again.");
    expect(toggle.checked).toBe(false);
    expect(google.getToken).not.toHaveBeenCalled();
    expect(kept()).toBeNull();
  });

  it("stays off, with nothing left behind, when our server or Google says no", async () => {
    api.me.registerDevice.mockRejectedValueOnce(new ApiError(403, "forbidden", "This account does not work in a shop"));
    show();
    const toggle = await theSwitch();
    fireEvent.click(toggle);
    expect((await screen.findByRole("alert")).textContent).toBe("This account does not work in a shop");
    expect(toggle.checked).toBe(false);
    expect(registration.unregister).toHaveBeenCalledTimes(1); // no notice comes, whatever the server kept
    expect(kept()).toBeNull();
    google.getToken.mockRejectedValueOnce(new Error("Messaging: A problem occurred while subscribing the user to FCM (messaging/token-subscribe-failed)."));
    fireEvent.click(toggle);
    expect(await screen.findByText("We couldn't set up notices in this browser. Check your connection and try again.")).toBeTruthy();
    expect(toggle.checked).toBe(false);
  });

  it("forgets this browser when it is switched off, and stays on when that can't be done", async () => {
    allowed = "granted";
    window.localStorage.setItem("gudmeal.partner-notices.v1", "address-1");
    show();
    const toggle = await theSwitch();
    expect(toggle.checked).toBe(true);
    api.me.forgetDevice.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    fireEvent.click(toggle);
    expect((await screen.findByRole("alert")).textContent).toBe("We couldn't reach Yummy Chops.");
    expect(toggle.checked).toBe(true);
    expect(kept()).toBe("address-1");
    fireEvent.click(toggle);
    fireEvent.click(toggle);
    await waitFor(() => expect(kept()).toBeNull());
    await waitFor(() => expect(registration.unregister).toHaveBeenCalledTimes(1));
    expect(api.me.forgetDevice.mock.calls).toEqual([["address-1"], ["address-1"]]); // the refused one, and one for two presses
    await waitFor(() => expect(toggle.checked).toBe(false));
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("tells our server again at every start: Google may have given the browser another address", async () => {
    allowed = "granted";
    window.localStorage.setItem("gudmeal.partner-notices.v1", "address-1");
    google.getToken.mockResolvedValueOnce("address-2");
    show();
    expect((await theSwitch()).checked).toBe(true);
    expect(api.me.registerDevice.mock.calls).toEqual([["address-2"]]);
    expect(kept()).toBe("address-2");
    cleanup();
    api.me.registerDevice.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    show();
    expect((await theSwitch()).checked).toBe(true); // our server still has what it heard last
    expect(kept()).toBe("address-2");
  });

  it("is off again when notices were forbidden in the browser's settings", async () => {
    allowed = "denied";
    window.localStorage.setItem("gudmeal.partner-notices.v1", "address-1");
    show();
    expect((await theSwitch()).checked).toBe(false);
    expect(api.me.registerDevice).not.toHaveBeenCalled();
  });
});

describe("signing out", () => {
  it("is what it was where notices were never switched on", async () => {
    show();
    pressSignOut();
    pressSignOut();
    await waitFor(() => expect(signedOut).toHaveBeenCalledTimes(1));
    expect(api.me.forgetDevice).not.toHaveBeenCalled();
  });

  it("forgets this browser first, while the server still knows who asks", async () => {
    allowed = "granted";
    window.localStorage.setItem("gudmeal.partner-notices.v1", "address-1");
    show();
    await theSwitch();
    pressSignOut();
    await waitFor(() => expect(signedOut).toHaveBeenCalled());
    expect(api.me.forgetDevice.mock.calls).toEqual([["address-1"]]);
    expect(api.me.forgetDevice.mock.invocationCallOrder[0]).toBeLessThan(signedOut.mock.invocationCallOrder[0]!);
    expect(registration.unregister).toHaveBeenCalledTimes(1);
    expect(kept()).toBeNull();
  });

  it("does not wait long for a server that says nothing: without its worker the browser shows no notice either", async () => {
    allowed = "granted";
    window.localStorage.setItem("gudmeal.partner-notices.v1", "address-1");
    show();
    await theSwitch();
    vi.useFakeTimers();
    api.me.forgetDevice.mockReturnValueOnce(new Promise(() => undefined));
    pressSignOut();
    await act(() => vi.advanceTimersByTimeAsync(2_900));
    expect(signedOut).not.toHaveBeenCalled();
    await act(() => vi.advanceTimersByTimeAsync(200));
    expect(signedOut).toHaveBeenCalledTimes(1);
    expect(registration.unregister).toHaveBeenCalledTimes(1);
    expect(kept()).toBeNull();
  });

  it("has the last word, also when Google answers the start only afterwards", async () => {
    allowed = "granted";
    window.localStorage.setItem("gudmeal.partner-notices.v1", "address-1");
    let late!: (address: string) => void;
    google.getToken.mockReturnValueOnce(new Promise((r) => { late = r; }));
    show();
    await waitFor(() => expect(google.getToken).toHaveBeenCalled());
    vi.useFakeTimers();
    pressSignOut();
    await act(() => vi.advanceTimersByTimeAsync(3_100));
    expect(signedOut).toHaveBeenCalledTimes(1);
    await act(async () => { late("address-2"); await vi.advanceTimersByTimeAsync(10); });
    expect(api.me.forgetDevice.mock.calls).toEqual([["address-2"]]);
    expect(registration.unregister).toHaveBeenCalledTimes(1);
    expect(kept()).toBeNull();
  });
});

describe("a session that ends by itself, with a new password for example", () => {
  it("also ends the notices: whoever sits here now has nothing to do with the orders", async () => {
    window.localStorage.setItem("gudmeal.partner-notices.v1", "address-1");
    session = { user: null, loading: true };
    const { rerender } = render(<Gate><p>the orders</p></Gate>);
    await act(async () => { await new Promise((r) => setTimeout(r, 50)); });
    expect(kept()).toBe("address-1"); // Firebase does not know yet who is signed in
    session = { user: { uid: "u1" }, loading: false };
    rerender(<Gate><p>the orders</p></Gate>);
    expect(screen.getByText("the orders")).toBeTruthy();
    expect(registration.unregister).not.toHaveBeenCalled();
    session = { user: null, loading: false };
    rerender(<Gate><p>the orders</p></Gate>);
    expect(goInstead).toHaveBeenCalledWith("/login");
    await waitFor(() => expect(registration.unregister).toHaveBeenCalledTimes(1));
    expect(kept()).toBeNull();
    expect(api.me.forgetDevice).not.toHaveBeenCalled(); // our server no longer knows who asks: Google tells it
  });

  it("asks nothing of a browser where notices were never switched on", async () => {
    session = { user: null, loading: false };
    render(<Gate><p>the orders</p></Gate>);
    await act(async () => { await new Promise((r) => setTimeout(r, 50)); });
    expect(goInstead).toHaveBeenCalledWith("/login");
    expect(container.getRegistration).not.toHaveBeenCalled();
  });
});

describe("the worker that shows them", () => {
  const source = readFileSync(resolve(import.meta.dirname, "../../public/notices-sw.js"), "utf-8");
  function start(tabs: { url: string; focus?: () => Promise<void>; postMessage?: (what: unknown) => void }[] = []) {
    const on: Record<string, (event: object) => void> = {};
    const self = {
      addEventListener: (type: string, listener: (event: object) => void) => { on[type] = listener; },
      skipWaiting: vi.fn(),
      registration: { showNotification: vi.fn(async (_title: string, _options: object) => undefined) },
      clients: { matchAll: vi.fn(async (_which: object) => tabs), openWindow: vi.fn(async (_page: string) => null) },
    };
    new Function("self", source)(self);
    const send = async (type: string, event: object) => {
      let work: Promise<unknown> | undefined;
      on[type]!({ ...event, waitUntil: (what: Promise<unknown>) => { work = what; } });
      await work;
    };
    return { ...self, push: (payload: unknown) => send("push", { data: { json: () => payload } }), send };
  }
  const data = { kind: "shop", note_id: "n-1", restaurant_id: "r-main", order_id: "o-1" };

  it("shows what our server wrote, and lets it ring again for newer news", async () => {
    const worker = start();
    await worker.push({ notification: { title: "New order", body: "6YXXN3: confirm it within 8 minutes", tag: "shop-o-1", renotify: true, requireInteraction: true }, data });
    expect(worker.registration.showNotification.mock.calls).toEqual([[
      "New order", { body: "6YXXN3: confirm it within 8 minutes", tag: "shop-o-1", renotify: true, requireInteraction: true, icon: "/icon.png", data },
    ]]);
    // Browsers refuse to ring again for a notice without a name.
    await worker.push({ notification: { title: "New order", renotify: true }, data });
    expect(worker.registration.showNotification.mock.calls[1]![1]).toMatchObject({ renotify: false });
    await worker.push({});
    await worker.send("push", {});
    expect(worker.registration.showNotification).toHaveBeenCalledTimes(2);
  });

  it("opens the page in a tab that is open already", async () => {
    const tab = { url: "https://partner.test/r/r-main/menu", focus: vi.fn(async () => undefined), postMessage: vi.fn() };
    const worker = start([{ url: "https://partner.test/login" }, tab]);
    const close = vi.fn();
    await worker.send("notificationclick", { notification: { close, data } });
    expect(close).toHaveBeenCalled();
    expect(worker.clients.matchAll).toHaveBeenCalledWith({ type: "window", includeUncontrolled: true });
    expect(tab.focus).toHaveBeenCalled();
    expect(tab.postMessage).toHaveBeenCalledWith({ page: "/r/r-main/orders?order=o-1" });
    expect(worker.clients.openWindow).not.toHaveBeenCalled();

    // What that tab does with it.
    show();
    act(() => { container.dispatchEvent(new MessageEvent("message", { data: { page: "/r/r-main/orders?order=o-1" } })); });
    expect(goTo.mock.calls).toEqual([["/r/r-main/orders?order=o-1"]]);
    act(() => { container.dispatchEvent(new MessageEvent("message", { data: { isFirebaseMessaging: true } })); }); // not ours
    expect(goTo).toHaveBeenCalledTimes(1);
  });

  it("opens the same pages as the list of notices", async () => {
    const worker = start();
    const pageOf = async (what: Record<string, string>) => {
      await worker.send("notificationclick", { notification: { close: vi.fn(), data: what } });
      return worker.clients.openWindow.mock.lastCall![0];
    };
    for (const what of [
      data, { ...data, order_id: "" }, { ...data, ticket_id: "t-1" }, { kind: "support", restaurant_id: "r-main", ticket_id: "t-2" }, { kind: "support", restaurant_id: "r-main" },
      { kind: "business", restaurant_id: "r-main", business_id: "YCB-1" }, { ...data, about: "menu" },
    ] as Record<string, string>[]) {
      expect(await pageOf(what)).toBe(noticePath({ kind: what.kind!, data: what }, "another"));
    }
    expect(await pageOf({ kind: "support", ticket_id: "t-2" })).toBe("/"); // our answer to somebody with several shops
  });

  it("lets a newer version of itself work at once", async () => {
    const worker = start();
    await worker.send("install", {});
    expect(worker.skipWaiting).toHaveBeenCalled();
  });
});
