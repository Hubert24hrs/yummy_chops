import { ApiError, type Complaint, type Restaurant } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense, type ComponentProps } from "react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 });

/** What is around every page of a shop: its name, the menu, whether it takes orders, and the news. */
let shop: Partial<Restaurant>;
let role = "manager";
/** Where else this person works. */
let others: Partial<Restaurant>[] = [];
const api = {
  partner: {
    orders: vi.fn(async () => []),
    menu: vi.fn(async () => ({ restaurant: shop })),
    restaurants: vi.fn(async () => [shop, ...others].map((restaurant) => ({ role, restaurant }))),
    complaints: vi.fn(async (): Promise<Partial<Complaint>[]> => []),
    setAccepting: vi.fn(async (_rid: string, _accepting: boolean, _minutes?: number) => ({})),
  },
  me: { unreadNotifications: vi.fn(async () => ({ unread: 0 })) },
};
let path = "/r/r-main/orders";
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: { uid: "u1", email: "cook@yummychops.test" }, loading: false, signOut: vi.fn() }) }));
vi.mock("next/navigation", () => ({ usePathname: () => path, useRouter: () => ({ replace: vi.fn() }) }));
vi.mock("next/link", () => ({ default: (props: ComponentProps<"a">) => <a {...props} /> }));

const { default: RestaurantLayout } = await import("./layout");
const known = <T,>(value: T) => Object.assign(Promise.resolve(value), { status: "fulfilled", value });
function show(over: Partial<Restaurant> = {}) {
  shop = { id: "r-main", name: "Ofada Hub", area: "Ikeja", vertical: "food", status: "active", is_accepting_orders: true, ...over };
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Suspense fallback={<p>Loading</p>}><RestaurantLayout params={known({ rid: "r-main" })}><p>the page</p></RestaurantLayout></Suspense>
    </QueryClientProvider>,
  );
}

beforeAll(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.clearAllMocks();
  window.localStorage.clear();
  path = "/r/r-main/orders";
  role = "manager";
  others = [];
});

describe("the menu of the site", () => {
  const entries = () => within(screen.getByRole("navigation", { name: "Main" })).getAllByRole("link").map((a) => a.textContent!.trim());

  it("speaks of a menu to a restaurant, and of products to other shops", async () => {
    show();
    await screen.findByRole("heading", { name: "Ofada Hub" });
    expect(entries().slice(0, 2)).toEqual(["Orders", "Menu"]);
    cleanup();
    show({ vertical: "pharmacy", name: "Allen Chemist" });
    await screen.findByRole("heading", { name: "Allen Chemist" });
    expect(entries().slice(0, 2)).toEqual(["Orders", "Products"]);
    expect(screen.getByRole("link", { name: "Products" }).getAttribute("href")).toBe("/r/r-main/menu");
  });

  it.each([
    ["owner", ["Orders", "Menu", "Complaints", "Insights", "Payouts", "Settings", "Business", "Help"]],
    ["manager", ["Orders", "Menu", "Complaints", "Insights", "Settings", "Help"]],
    ["staff", ["Orders", "Menu", "Complaints", "Help"]],
    ["a role that this page does not know", ["Orders", "Menu", "Complaints", "Insights", "Payouts", "Settings", "Help"]],
  ])("offers to %s what the server lets them do", async (who, offered) => {
    role = who;
    show();
    await screen.findByRole("heading", { name: "Ofada Hub" });
    await waitFor(() => expect(entries()).toEqual(offered));
  });

  it("hides nothing while it is not known who somebody is here: the server decides", async () => {
    role = "staff";
    api.partner.restaurants.mockRejectedValueOnce(new ApiError(500, "internal_error", "Something went wrong"));
    show();
    await screen.findByRole("heading", { name: "Ofada Hub" });
    expect(entries()).toEqual(["Orders", "Menu", "Complaints", "Insights", "Payouts", "Settings", "Help"]);
  });

  it("leads somebody who works in several shops back to the choice", async () => {
    show();
    await screen.findByRole("heading", { name: "Ofada Hub" });
    expect(screen.queryByRole("link", { name: "Change shop" })).toBeNull();
    cleanup();
    others = [{ id: "r-lekki", name: "Lekki Chemist", area: "Lekki" }];
    show();
    expect((await screen.findByRole("link", { name: "Change shop" })).getAttribute("href")).toBe("/");
  });

  it("counts the complaints that our team still waits for the shop with", async () => {
    const reply = { at: "2026-12-25T17:45:54Z", by_name: null, text: "Sorry, it was left on the counter." };
    api.partner.complaints.mockResolvedValueOnce([
      { id: "1", can_reply: true, shop_response: null }, { id: "2", can_reply: true, shop_response: null },
      { id: "3", can_reply: true, shop_response: reply }, { id: "4", can_reply: false, shop_response: null }, // solved without the shop
    ]);
    show();
    expect(await screen.findByRole("link", { name: "Complaints 2 without an answer" })).toBeTruthy();
  });

  it("marks the page that is open, and the notices with a dot when there are new ones", async () => {
    path = "/r/r-main/help/t-1";
    api.me.unreadNotifications.mockResolvedValueOnce({ unread: 3 });
    show();
    const bell = await screen.findByRole("link", { name: "Notices, 3 new" });
    expect(bell.getAttribute("href")).toBe("/r/r-main/notices");
    expect(screen.getByRole("link", { name: "Help" }).getAttribute("aria-current")).toBe("page");
    cleanup();
    api.me.unreadNotifications.mockRejectedValueOnce(new ApiError(404, "not_found", "Not Found")); // a server from before
    show();
    await waitFor(() => expect(api.me.unreadNotifications).toHaveBeenCalledTimes(2));
    expect(await screen.findByRole("link", { name: "Notices" })).toBeTruthy();
  });
});

describe("pausing orders", () => {
  it("pauses for some minutes, or until somebody opens again", async () => {
    show();
    const opener = await screen.findByRole("button", { name: "Pause orders" });
    expect(screen.getByText("Accepting orders")).toBeTruthy();
    opener.focus();
    fireEvent.click(opener);
    const box = within(screen.getByRole("dialog", { name: "Pause orders" }));
    expect(box.getAllByRole("button").map((b) => b.textContent)).toEqual(["✕", "15 minutes", "30 minutes", "1 hour", "2 hours", "Until I open again"]);
    let done!: () => void;
    api.partner.setAccepting.mockImplementationOnce(() => new Promise((resolve) => {
      done = () => { shop = { ...shop, is_accepting_orders: false, paused_until: "2099-12-25T13:20:00Z" }; resolve({}); };
    }));
    fireEvent.click(box.getByRole("button", { name: "2 hours" }));
    fireEvent.click(box.getByRole("button", { name: "2 hours" })); // before the page could switch it off
    await waitFor(() => expect(box.getByRole("button", { name: "2 hours" })).toHaveProperty("disabled", true));
    expect(api.partner.setAccepting.mock.calls).toEqual([["r-main", false, 120]]);
    done();
    expect(await screen.findByText("Paused until 25 Dec, 2:20 PM")).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();

    api.partner.setAccepting.mockImplementationOnce(async () => { shop = { ...shop, is_accepting_orders: true, paused_until: null }; return {}; });
    fireEvent.click(screen.getByRole("button", { name: "Open again" }));
    await screen.findByText("Accepting orders");
    expect(api.partner.setAccepting).toHaveBeenLastCalledWith("r-main", true, undefined);

    api.partner.setAccepting.mockImplementationOnce(async () => { shop = { ...shop, is_accepting_orders: false }; return {}; });
    fireEvent.click(screen.getByRole("button", { name: "Pause orders" }));
    fireEvent.click(screen.getByRole("button", { name: "Until I open again" }));
    expect(await screen.findByText("Paused")).toBeTruthy();
    expect(api.partner.setAccepting).toHaveBeenLastCalledWith("r-main", false, undefined);
  });

  it("gives the focus back to the button when nothing was chosen", async () => {
    show();
    const opener = await screen.findByRole("button", { name: "Pause orders" });
    opener.focus();
    fireEvent.click(opener);
    screen.getByRole("button", { name: "Close" }).focus();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    await waitFor(() => expect(document.activeElement).toBe(opener));
    expect(api.partner.setAccepting).not.toHaveBeenCalled();
  });

  it("shows why the server says no", async () => {
    show();
    const no = "Your shop is not taking orders at the moment, so there is nothing to pause.";
    api.partner.setAccepting.mockRejectedValueOnce(new ApiError(422, "validation_failed", no));
    fireEvent.click(await screen.findByRole("button", { name: "Pause orders" }));
    fireEvent.click(screen.getByRole("button", { name: "15 minutes" }));
    expect((await within(screen.getByRole("dialog")).findByRole("alert")).textContent).toBe(no);
    // Closed and opened again: the old answer is gone.
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    fireEvent.click(screen.getByRole("button", { name: "Pause orders" }));
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("sees by itself that a pause is over", async () => {
    vi.useFakeTimers({ now: new Date("2026-12-25T13:00:00Z") });
    const pass = (seconds: number) => act(async () => { await vi.advanceTimersByTimeAsync(seconds * 1000); });
    show({ is_accepting_orders: false, paused_until: "2026-12-25T13:15:00Z" });
    await pass(0.05);
    expect(screen.getByText("Paused until 2:15 PM")).toBeTruthy();
    await pass(14 * 60);
    expect(api.partner.menu).toHaveBeenCalledTimes(1); // it does not ask all the time
    shop = { ...shop, is_accepting_orders: true, paused_until: null }; // as the server reads it then
    await pass(62);
    expect(screen.getByText("Accepting orders")).toBeTruthy();
  });

  it("sees within a minute what a colleague did on another screen", async () => {
    vi.useFakeTimers();
    const pass = (seconds: number) => act(async () => { await vi.advanceTimersByTimeAsync(seconds * 1000); });
    show();
    await pass(0.05);
    expect(screen.getByText("Accepting orders")).toBeTruthy();
    shop = { ...shop, is_accepting_orders: false };
    await pass(61);
    expect(screen.getByText("Paused")).toBeTruthy();
    expect(api.partner.menu).toHaveBeenCalledTimes(1); // the whole menu is not read for that
  });

  it("is not undone by an answer from just before", async () => {
    vi.useFakeTimers();
    const pass = (seconds: number) => act(async () => { await vi.advanceTimersByTimeAsync(seconds * 1000); });
    show();
    await pass(0.05);
    const open = shop;
    let answer!: () => void;
    api.partner.restaurants.mockImplementationOnce(() => new Promise((resolve) => { answer = () => resolve([{ role, restaurant: open }]); }));
    await pass(60); // the look of every minute is on its way
    api.partner.setAccepting.mockImplementationOnce(async () => { shop = { ...shop, is_accepting_orders: false }; return {}; });
    fireEvent.click(screen.getByRole("button", { name: "Pause orders" }));
    fireEvent.click(screen.getByRole("button", { name: "Until I open again" }));
    await pass(0.05);
    answer();
    await pass(0.05);
    expect(screen.getByText("Paused")).toBeTruthy();
  });

  it("is not there for a shop that our team suspended: it says so, and where to ask why", async () => {
    show({ status: "suspended" });
    expect(await screen.findByText("Suspended: customers can't order")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Write to our team" }).getAttribute("href")).toBe("/r/r-main/help");
    expect(screen.queryByText("Accepting orders")).toBeNull();
    expect(screen.queryByRole("button", { name: "Pause orders" })).toBeNull();
    expect(screen.getByText("the page")).toBeTruthy(); // the orders that it has go on
  });

  it("tells a shop that has never been open what to do first, in its own words", async () => {
    show({ status: "pending", is_accepting_orders: false });
    expect((await screen.findByText(/isn't live yet/)).parentElement!.textContent)
      .toBe("Your shop isn't live yet. Add at least one item to your menu, then press Open for orders, and customers will see it.");
    expect(screen.queryByText("Paused")).toBeNull();
    const no = "Add at least one available item to your menu before opening for orders";
    api.partner.setAccepting.mockRejectedValueOnce(new ApiError(422, "validation_failed", no));
    fireEvent.click(screen.getByRole("button", { name: "Open for orders" }));
    expect((await screen.findByRole("alert")).textContent).toBe(no);
    expect(api.partner.setAccepting).toHaveBeenCalledWith("r-main", true, undefined);
    cleanup();

    show({ status: "pending", is_accepting_orders: false, vertical: "grocery" });
    expect((await screen.findByText(/isn't live yet/)).parentElement!.textContent).toMatch(/at least one product to your product list/);
    cleanup();
    show({ status: "pending", is_accepting_orders: false, menu_restaurant_id: "r-first" });
    expect((await screen.findByText(/isn't live yet/)).parentElement!.textContent)
      .toBe("This branch isn't live yet. It sells the menu of your main branch: press Open for orders when it is ready, and customers nearby will see it.");
  });
});
