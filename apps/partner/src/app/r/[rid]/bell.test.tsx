import type { ApiError as ApiErrorType, Order } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider, focusManager, onlineManager } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { Suspense, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/** New orders ring on every page of a shop's site until somebody answers them, and an order that was called off is said
 * aloud too (ADR-0040). */
const order = (over: Partial<Order>): Order => ({
  id: `o-${over.short_code}`, status: "submitted_to_restaurant", accepted_at: null, cancelled_at: null, cancellation: null, ...over,
} as Order);

let board: Order[] = [];
let ended: Record<string, Order> = {};
let left = 480;
/** What the other branches of this person have, by branch. */
let elsewhere: Record<string, Order[]> = {};
/** Every answer is new, as from the server: the seconds left to answer go down. */
const answer = async (rid: string) => (rid === "r-main" ? board : elsewhere[rid] ?? [])
  .map((o) => (o.status === "submitted_to_restaurant" ? { ...o, accept_seconds_left: (left = Math.max(0, left - 5)) } : { ...o }));
const branch = (id: string, branch_name: string, area: string, over = {}) => ({ role: "owner", restaurant: { id, name: "Ofada Hub", business_id: "YC-OFH-1", branch_name, area, ...over } });
const mainShop = { id: "r-main", name: "Ofada Hub", area: "Ikeja", status: "active", is_accepting_orders: true };
const api = {
  partner: {
    orders: vi.fn(answer),
    menu: vi.fn(async () => ({ restaurant: mainShop })),
    restaurants: vi.fn(async (): Promise<ReturnType<typeof branch>[]> => []),
    complaints: vi.fn(async () => []),
  },
  me: { unreadNotifications: vi.fn(async () => ({ unread: 0 })) },
  orders: { get: vi.fn(async (id: string) => ended[id]!) },
};
let path = "/r/r-main/menu";
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: { uid: "u1", email: "cook@yummychops.test" }, loading: false, signOut: vi.fn() }) }));
vi.mock("next/navigation", () => ({ usePathname: () => path, useRouter: () => ({ replace: vi.fn(), push: vi.fn() }) }));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: ReactNode }) => <a href={href}>{children}</a> }));

/** The computer's sound output. `allowed`: whether the browser lets a page play before it was touched. */
class FakeAudio extends EventTarget {
  static all: FakeAudio[] = [];
  static allowed = true;
  static touched = false;
  tones: { frequency: { value: number } }[] = [];
  state = FakeAudio.allowed ? "running" : "suspended";
  currentTime = 0;
  destination = {};
  constructor() { super(); FakeAudio.all.push(this); }
  createOscillator() {
    const tone = { type: "", frequency: { value: 0 }, connect: (to: unknown) => to, start() {}, stop() {} };
    this.tones.push(tone);
    return tone;
  }
  createGain() { return { gain: { setValueAtTime() {}, exponentialRampToValueAtTime() {} }, connect: (to: unknown) => to }; }
  resume() {
    if (!FakeAudio.touched) return new Promise(() => {}); // the browser waits for a touch
    this.state = "running";
    this.dispatchEvent(new Event("statechange"));
    return Promise.resolve();
  }
}
const ORDER = [660, 880, 1100, 660, 880, 1100];
const CANCELLED = [660, 440, 330];
const heard = () => FakeAudio.all.flatMap((a) => a.tones.map((t) => t.frequency.value));
const rings = () => heard().length / ORDER.length;
const pass = (seconds: number) => act(async () => { await vi.advanceTimersByTimeAsync(seconds * 1000); });

const known = <T,>(value: T) => Object.assign(Promise.resolve(value), { status: "fulfilled", value });
let RestaurantLayout: typeof import("./layout").default;
let Home: typeof import("../../page").default;
let ApiError: typeof ApiErrorType;
const page = (qc: QueryClient) => (
  <QueryClientProvider client={qc}>
    <Suspense fallback={<p>Loading</p>}><RestaurantLayout params={known({ rid: "r-main" })}><p>the page</p></RestaurantLayout></Suspense>
  </QueryClientProvider>
);
async function open(at = "/r/r-main/menu") {
  path = at;
  const qc = new QueryClient({ defaultOptions: { queries: { staleTime: 10_000, retry: 1 } } }); // as in components/providers.tsx
  const view = render(page(qc));
  await pass(0.05);
  return { again: async (to: string) => { path = to; view.rerender(page(qc)); await pass(0.05); }, close: view.unmount };
}

beforeEach(async () => {
  vi.useFakeTimers();
  vi.stubGlobal("AudioContext", FakeAudio);
  FakeAudio.all = [];
  FakeAudio.allowed = true;
  FakeAudio.touched = false;
  board = [];
  elsewhere = {};
  ended = {};
  api.orders.get.mockImplementation(async (id) => ended[id]!);
  api.partner.restaurants.mockImplementation(async () => []);
  left = 480;
  window.localStorage.clear();
  vi.resetModules(); // each test starts with a page that was just opened
  RestaurantLayout = (await import("./layout")).default;
  Home = (await import("../../page")).default;
  ({ ApiError } = await import("@gudmeal/api-client"));
});
afterEach(() => {
  cleanup();
  focusManager.setFocused(undefined);
  onlineManager.setOnline(true);
  api.partner.orders.mockImplementation(answer);
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("the bell on every page of a shop's site", () => {
  it("rings at once for an order that waits, and again every 20 seconds until somebody answers", async () => {
    board = [order({ short_code: "K7Q2AB" })];
    await open();
    expect(heard()).toEqual(ORDER); // it was there already when the page was opened
    expect(document.title).toBe("(1) New orders · Yummy Chops Partner");
    expect(screen.getByRole("link", { name: /A new order is waiting for your answer/ }).getAttribute("href")).toBe("/r/r-main/orders");

    await pass(19);
    expect(rings()).toBe(1); // the list was asked for three times since: that is no news
    expect(api.partner.orders.mock.calls.length).toBeGreaterThanOrEqual(4);
    await pass(2);
    expect(rings()).toBe(2);
    await pass(20);
    expect(rings()).toBe(3);

    board = [order({ short_code: "K7Q2AB", status: "restaurant_accepted" })];
    await pass(5);
    const before = rings();
    await pass(60);
    expect(rings()).toBe(before);
    expect(document.title).toBe("Yummy Chops Partner");
    expect(screen.queryByRole("link", { name: /waiting for your answer/ })).toBeNull();
  });

  it("goes on in a background tab, and rings at once for one more order, through one sound output", async () => {
    focusManager.setFocused(false);
    board = [order({ short_code: "AAAAA1" })];
    await open("/r/r-main/orders");
    expect(rings()).toBe(1);
    board = [...board, order({ short_code: "BBBBB2" })];
    await pass(6);
    expect(rings()).toBe(2);
    expect(document.title).toBe("(2) New orders · Yummy Chops Partner");
    expect(FakeAudio.all).toHaveLength(1);
    expect(screen.queryByRole("link", { name: /waiting for your answer/ })).toBeNull(); // the board shows them
  });

  it("has one switch for the sound, which the device remembers", async () => {
    board = [order({ short_code: "K7Q2AB" })];
    const first = await open();
    fireEvent.click(screen.getByRole("switch", { name: "Sound for new orders" }));
    await pass(60);
    expect(rings()).toBe(1);
    first.close();

    board = [order({ short_code: "CCCCC3" })];
    await open();
    await pass(30);
    expect(screen.getByRole("switch", { name: "Sound for new orders" })).toHaveProperty("checked", false);
    expect(rings()).toBe(1);
    expect(document.title).toBe("(1) New orders · Yummy Chops Partner"); // silent, but not unseen
    fireEvent.click(screen.getByRole("switch", { name: "Sound for new orders" }));
    await pass(0.1);
    expect(rings()).toBe(2);
  });

  it("says that the browser keeps the page silent, and rings once when somebody touches it", async () => {
    FakeAudio.allowed = false;
    board = [order({ short_code: "K7Q2AB" })];
    await open();
    expect(screen.queryByText(/Your browser keeps this page silent/)).toBeNull(); // it may need a moment
    await pass(45);
    expect(screen.getByText(/Your browser keeps this page silent until you touch it/)).toBeTruthy();
    expect(heard()).toEqual([]); // nothing is saved up to sound all at once later
    FakeAudio.touched = true;
    fireEvent.click(screen.getByRole("button", { name: "Let it ring" }));
    await pass(0.1);
    expect(heard()).toEqual(ORDER);
    expect(screen.queryByText(/Your browser keeps this page silent/)).toBeNull();
  });

  it("works without a sound output", async () => {
    vi.stubGlobal("AudioContext", undefined);
    board = [order({ short_code: "K7Q2AB" })];
    await open();
    await pass(25);
    expect(screen.getByRole("link", { name: /A new order is waiting/ })).toBeTruthy();
  });

  it("says so when new orders can't be checked: a quiet page must not look like a quiet day", async () => {
    await open();
    api.partner.orders.mockRejectedValue(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    await pass(6);
    expect(screen.getByText(/New orders can't be checked right now/)).toBeTruthy();
    api.partner.orders.mockImplementation(answer);
    await pass(6);
    expect(screen.queryByText(/New orders can't be checked right now/)).toBeNull();
  });

  it("goes on checking in a background tab after a check that failed", async () => {
    focusManager.setFocused(false);
    await open();
    api.partner.orders.mockRejectedValueOnce(new ApiError(0, "network_error", "offline"));
    await pass(6);
    expect(screen.getByText(/New orders can't be checked right now/)).toBeTruthy();
    board = [order({ short_code: "K7Q2AB" })];
    await pass(5);
    expect(rings()).toBe(1);
    expect(screen.queryByText(/New orders can't be checked right now/)).toBeNull();
  });

  it("says so too when the browser knows that it is offline, and looks at once when it is back", async () => {
    await open();
    onlineManager.setOnline(false);
    api.partner.orders.mockRejectedValue(new ApiError(0, "network_error", "offline"));
    await pass(6);
    expect(screen.getByText(/New orders can't be checked right now/)).toBeTruthy();
    board = [order({ short_code: "K7Q2AB" })];
    api.partner.orders.mockImplementation(answer);
    onlineManager.setOnline(true);
    await pass(0.1);
    expect(rings()).toBe(1);
  });

  it("does not ring for ever when the connection is gone: only as long as the order can be answered", async () => {
    left = 70; // 65 seconds in the first answer
    board = [order({ short_code: "K7Q2AB" })];
    await open();
    api.partner.orders.mockRejectedValue(new ApiError(0, "network_error", "offline"));
    await pass(61);
    expect(rings()).toBe(4); // at once, and after 20, 40 and 60 seconds
    await pass(300);
    expect(rings()).toBe(4);
    expect(document.title).toBe("(1) New orders · Yummy Chops Partner"); // it is not known what became of it
  });

  it("goes on ringing while the server still lists the order, also with a connection that comes and goes", async () => {
    left = 10; // the time to answer is over long before the end
    board = [order({ short_code: "K7Q2AB" })];
    let checks = 0;
    api.partner.orders.mockImplementation(async () => {
      if ((checks += 1) % 2 === 0) throw new ApiError(0, "network_error", "offline");
      return answer("r-main");
    });
    await open();
    await pass(121);
    expect(rings()).toBe(7); // every 20 seconds: the shop can still answer
  });

  it("does not stop for a server that does not say how long the shop has", async () => {
    board = [order({ short_code: "K7Q2AB" })];
    api.partner.orders.mockImplementationOnce(async () => board);
    await open();
    api.partner.orders.mockRejectedValue(new ApiError(0, "network_error", "offline"));
    await pass(61);
    expect(rings()).toBe(4);
  });

  it("leaves nothing in the title of a page that has no bell", async () => {
    board = [order({ short_code: "K7Q2AB" })];
    const { close } = await open("/r/r-main/orders");
    expect(document.title).toBe("(1) New orders · Yummy Chops Partner");
    close(); // signed out, or on the way to another shop
    expect(document.title).toBe("Yummy Chops Partner");
  });

  it("puts the count back into the title on the next page", async () => {
    board = [order({ short_code: "K7Q2AB" })];
    const { again } = await open("/r/r-main/menu");
    document.title = "Yummy Chops Partner"; // what Next.js writes when the page changes
    await again("/r/r-main/insights");
    expect(document.title).toBe("(1) New orders · Yummy Chops Partner");
  });

  it("keeps the count in the title when an order is opened or closed: Next.js writes the title again for that", async () => {
    board = [order({ short_code: "K7Q2AB" })];
    await open("/r/r-main/orders");
    const fresh = document.head.insertBefore(document.createElement("title"), document.head.querySelector("title"));
    fresh.textContent = "Yummy Chops Partner"; // as React puts the title of a page into the document
    await pass(0);
    expect(document.title).toBe("(1) New orders · Yummy Chops Partner");
    fresh.remove();
  });

  it("shows a new order above the list of finished ones, where the board is not in view", async () => {
    const { again } = await open("/r/r-main/orders/finished");
    expect(document.title).toBe("Orders · Yummy Chops Partner");
    board = [order({ short_code: "K7Q2AB" })];
    await pass(6);
    expect(screen.getByRole("link", { name: /A new order is waiting for your answer/ }).getAttribute("href")).toBe("/r/r-main/orders");
    await again("/r/r-main/orders");
    expect(screen.queryByRole("link", { name: /waiting for your answer/ })).toBeNull();
  });
});

describe("the other branches of the same person", () => {
  const branches = [branch("r-main", "Ikeja GRA", "Ikeja"), branch("r-lekki", "Lekki", "Lekki"), branch("r-yaba", "Yaba Tech", "Yaba")];

  it("rings for a new order at any of them, and says where it is, also on this one's board", async () => {
    api.partner.restaurants.mockResolvedValue(branches);
    board = [order({ short_code: "HERE11" })];
    await open("/r/r-main/orders");
    expect(rings()).toBe(1);
    expect(screen.queryByRole("link", { name: /is waiting/ })).toBeNull(); // the board shows it
    elsewhere = { "r-yaba": [order({ short_code: "THERE1" })] };
    await pass(15);
    expect(rings()).toBe(2); // at once: it is news
    const link = screen.getByRole("link", { name: "A new order is waiting at Ofada Hub, Yaba Tech branch · Yaba. See it" });
    expect(link.getAttribute("href")).toBe("/r/r-yaba/orders");
    expect(document.title).toBe("(2) New orders · Yummy Chops Partner");

    board = [];
    elsewhere = { "r-lekki": [order({ short_code: "L1" }), order({ short_code: "L2" })] };
    await pass(15);
    expect(screen.getByRole("link", { name: "2 new orders are waiting at Ofada Hub, Lekki branch. See them" }).getAttribute("href")).toBe("/r/r-lekki/orders");
    elsewhere = {};
    await pass(16);
    const before = rings();
    await pass(60);
    expect(rings()).toBe(before);
  });

  it("asks for them less often than for the shop on the screen", async () => {
    api.partner.restaurants.mockResolvedValue(branches);
    await open();
    api.partner.orders.mockClear();
    await pass(60);
    const asked = (id: string) => api.partner.orders.mock.calls.filter(([rid]) => rid === id).length;
    expect([asked("r-main"), asked("r-lekki"), asked("r-yaba")]).toEqual([12, 4, 4]);
  });

  it("says so when one of them can't be checked, or when it is not known which they are", async () => {
    api.partner.restaurants.mockResolvedValue(branches);
    api.partner.orders.mockImplementation(async (rid) => {
      if (rid === "r-yaba") throw new ApiError(500, "internal_error", "Something went wrong");
      return answer(rid);
    });
    const first = await open();
    expect(screen.getByText(/New orders can't be checked right now/)).toBeTruthy();
    api.partner.orders.mockImplementation(answer);
    await pass(16);
    expect(screen.queryByText(/New orders can't be checked right now/)).toBeNull();
    first.close();

    api.partner.restaurants.mockRejectedValue(new ApiError(500, "internal_error", "Something went wrong"));
    await open();
    await pass(2); // the second try fails too
    expect(screen.getByText(/New orders can't be checked right now/)).toBeTruthy();
    api.partner.restaurants.mockResolvedValue(branches);
    await pass(16);
    expect(screen.queryByText(/New orders can't be checked right now/)).toBeNull();
  });

  it("rings where somebody chooses one of them too, with its own switch", async () => {
    api.partner.restaurants.mockResolvedValue(branches.slice(1));
    elsewhere = { "r-yaba": [order({ short_code: "THERE1" })] };
    path = "/";
    render(<QueryClientProvider client={new QueryClient()}><Home /></QueryClientProvider>);
    await pass(0.05);
    expect(screen.getByRole("heading", { name: "Choose a shop or branch" })).toBeTruthy();
    expect(rings()).toBe(1);
    expect(document.title).toBe("(1) New orders · Yummy Chops Partner");
    expect(screen.getByRole("link", { name: /waiting at Ofada Hub, Yaba Tech branch/ }).getAttribute("href")).toBe("/r/r-yaba/orders");
    expect(Object.keys(window.localStorage)).toEqual(["gudmeal.partner-sound.v1"]); // no list of orders for a shop that is not chosen
    fireEvent.click(screen.getByRole("switch", { name: "Sound for new orders" }));
    await pass(60);
    expect(rings()).toBe(1);
  });
});

describe("an order that was called off", () => {
  const cooking = order({ short_code: "AP3YAH", status: "preparing", accepted_at: "2026-12-25T13:01:56Z" });
  const calledOff = (by: "customer" | "shop" | "system" | "team", text: string, over: Partial<Order> = {}) =>
    ({ ...cooking, status: "refund_pending", cancelled_at: "2026-12-25T13:20:00Z", cancellation: { by, text }, ...over }) as Order;

  it("is announced with its reason and its own sound until the shop has seen it", async () => {
    board = [cooking];
    const first = await open();
    ended = { "o-AP3YAH": calledOff("customer", "The customer cancelled this order.") };
    board = [];
    await pass(6);
    const box = screen.getByRole("alert");
    expect(box.textContent).toContain("Order AP3YAH was cancelled");
    expect(box.textContent).toContain("The customer cancelled this order. Please stop working on it.");
    expect(heard()).toEqual(CANCELLED);
    await pass(60);
    expect(heard()).toEqual(CANCELLED); // said once
    expect(api.orders.get).toHaveBeenCalledTimes(1);
    first.close();

    const next = await open("/r/r-main/orders"); // the page was opened again before anybody saw it
    fireEvent.click(screen.getByRole("button", { name: /^OK, I have seen/ }));
    await pass(0.1);
    expect(screen.queryByRole("alert")).toBeNull();
    next.close();
    await open();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("does not push new orders out of sight", async () => {
    board = [cooking];
    await open();
    ended = { "o-AP3YAH": calledOff("customer", "The customer cancelled this order.") };
    board = [order({ short_code: "K7Q2AB" })];
    await pass(6);
    const link = screen.getByRole("link", { name: /A new order is waiting for your answer/ });
    expect(link.compareDocumentPosition(screen.getByRole("alert"))).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  });

  it("is announced when it happened while the page was closed", async () => {
    board = [order({ short_code: "K7Q2AB" })];
    (await open()).close();
    board = [];
    ended = { "o-K7Q2AB": calledOff("system", "It was not accepted in time, so the customer gets a refund.", { id: "o-K7Q2AB", short_code: "K7Q2AB", accepted_at: null }) };
    await open();
    expect(screen.getByRole("alert").textContent).toContain("Order K7Q2AB was cancelled");
    expect(screen.getByRole("alert").textContent).not.toContain("stop working"); // nobody had started
  });

  it.each([true, false])("is looked up again when the connection was lost (tab in front: %s)", async (inFront) => {
    focusManager.setFocused(inFront);
    board = [cooking];
    await open();
    ended = { "o-AP3YAH": calledOff("team", "Our team cancelled this order.") };
    api.orders.get.mockRejectedValueOnce(new ApiError(0, "network_error", "offline"));
    board = [];
    await pass(6);
    expect(screen.queryByRole("alert")).toBeNull();
    await pass(16);
    expect(screen.getByRole("alert").textContent).toContain("Our team cancelled this order.");
  });

  it("is announced when the only thing in it was sold out and the customer did not answer in time", async () => {
    board = [cooking];
    await open();
    const change = (answered_by: string) => [{ id: "c1", state: "order_cancelled", answered_by }] as unknown as Order["changes"];
    ended = { "o-AP3YAH": calledOff("shop", "You could not fulfil this order: chapman is sold out.", { changes: change("nobody") }) };
    board = [];
    await pass(6);
    expect(screen.getByRole("alert").textContent).toContain("chapman is sold out. Please stop working on it.");
    fireEvent.click(screen.getByRole("button", { name: /^OK, I have seen/ }));

    // The customer had said so at checkout: the shop pressed the button that called it off, and knew it would.
    board = [order({ ...cooking, id: "o-RULE", short_code: "RULE" })];
    await pass(6);
    ended = { "o-RULE": calledOff("shop", "You could not fulfil this order: chapman is sold out.", { id: "o-RULE", changes: change("rule") }) };
    board = [];
    await pass(6);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("is no news when the shop did it, when it was handed over, or when a rider has collected it", async () => {
    const [mine, handed, collected] = ["MMMMM1", "HHHHH2", "CCCCC3"].map((code) => order({ ...cooking, id: `o-${code}`, short_code: code }));
    board = [mine!, handed!, collected!];
    const first = await open();
    ended = {
      "o-MMMMM1": calledOff("shop", "You could not fulfil this order: the kitchen is closed.", { id: "o-MMMMM1" }),
      "o-HHHHH2": { ...handed!, status: "completed" },
    };
    board = [{ ...collected!, status: "picked_up" }];
    await pass(6);
    board = []; // delivered
    await pass(6);
    expect(screen.queryByRole("alert")).toBeNull();
    expect(heard()).toEqual([]);
    expect(api.orders.get.mock.calls.map(([id]) => id).sort()).toEqual(["o-HHHHH2", "o-MMMMM1"]); // the collected one is not asked for
    first.close();
    await open();
    expect(api.orders.get).toHaveBeenCalledTimes(2); // and nothing is asked twice
  });

  it("is forgotten when this person may not read it any more", async () => {
    board = [cooking];
    const first = await open();
    api.orders.get.mockRejectedValue(new ApiError(404, "not_found", "Order not found"));
    board = [];
    await pass(6);
    first.close();
    await open();
    expect(api.orders.get).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

