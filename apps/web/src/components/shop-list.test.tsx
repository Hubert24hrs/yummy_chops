import { ApiError, type RestaurantCard } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useMemo, useSyncExternalStore, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/** The address of the page. Next.js follows it when a page changes it through the browser's own History API; so does this. */
const followers = new Set<() => void>();
const replaceState = window.history.replaceState.bind(window.history);
window.history.replaceState = (...change) => { replaceState(...change); followers.forEach((f) => f()); };
const follow = (f: () => void) => { followers.add(f); return () => { followers.delete(f); }; };
function useSearchParams() {
  const search = useSyncExternalStore(follow, () => window.location.search);
  return useMemo(() => new URLSearchParams(search), [search]);
}
const goTo = (query: string) => window.history.replaceState(null, "", `/food${query}`);
const address = () => decodeURIComponent(window.location.search);

type Query = Record<string, unknown>;
const restaurants = vi.fn<(q: Query) => Promise<RestaurantCard[]>>();
const search = vi.fn<(...asked: unknown[]) => Promise<unknown>>();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), back: vi.fn() }), usePathname: () => "/food", useSearchParams }));
vi.mock("next/link", () => ({ default: ({ href, children, ...rest }: { href: string; children: ReactNode }) => <a href={href} {...rest}>{children}</a> }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: null }) }));
vi.mock("@/lib/api", () => ({
  useApi: () => ({}),
  publicApi: {
    catalog: {
      publicConfig: async () => ({}),
      categories: async () => [{ id: "local", name: "Local food", emoji: "🍲", merchants: 2 }],
      cuisines: async () => [{ name: "Grills", restaurants: 1 }, { name: "Nigerian", restaurants: 1 }],
      restaurants: (q: Query) => restaurants(q), search: (...asked: unknown[]) => search(...asked),
    },
  },
}));

const { VerticalPage } = await import("./vertical-page");
const { RestaurantBrowser } = await import("@/app/restaurants/restaurant-browser");
const { LocationProvider } = await import("@/lib/location");

const shop = (id: string, name: string, rating: number, over: Partial<RestaurantCard> = {}): RestaurantCard => ({
  id, vertical: "food", city: "lagos", name, slug: id, description: "", cuisines: ["Nigerian"], tags: [], image_url: null, cover_url: null,
  area: "Lekki Phase 1", rating, rating_count: 410, price_level: 2, is_open: true, is_accepting_orders: true, paused_until: null, is_featured: false,
  next_opening_at: null, distance_km: 1.56, eta_minutes: 34, delivery_fee_kobo: 80_000, min_order_kobo: 0, supports_delivery: true,
  supports_pickup: true, delivers_to_location: true, promotions: [], location: { lat: 6.4478, lng: 3.4723 }, badge: null, ...over,
});
const JOLLOF = shop("r-jollof-junction", "Jollof Junction", 4.7);
const SUYA = shop("r-suya-lane", "Suya Lane", 4.8, { cuisines: ["Grills"], location: { lat: 6.4281, lng: 3.4219 } });
const NEW = shop("r-new", "Mama Put", 0, { location: null });

/** What the page always asks for: the shops near the chosen address. */
const NEAR = { lat: 6.4478, lng: 3.4723, city: "lagos", vertical: "food", limit: 100 };
const patient = { timeout: 8000 };

function show(page: ReactNode = <VerticalPage vertical="food" />) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><LocationProvider>{page}</LocationProvider></QueryClientProvider>);
  return client;
}
/** The names on the cards of the list, from the top. */
const listed = () => screen.queryAllByRole("heading", { level: 3 }).map((h) => h.textContent);
const chip = (name: string | RegExp) => within(screen.getByRole("group", { name: "Filters" })).getByRole("button", { name });
const isOn = (name: string | RegExp) => chip(name).getAttribute("aria-pressed") === "true";
const sortBy = () => screen.getByRole<HTMLSelectElement>("combobox", { name: "Sort by" });
const box = () => screen.getByRole<HTMLInputElement>("searchbox");
const type = (value: string) => fireEvent.change(box(), { target: { value } });

beforeEach(() => {
  goTo("");
  restaurants.mockReset().mockImplementation(async (q) => [JOLLOF, SUYA, NEW]
    .filter((s) => s.rating >= Number(q.min_rating ?? 0) && s.name.toLowerCase().includes(String(q.q ?? "").toLowerCase())));
  search.mockReset().mockResolvedValue({ items: [], restaurants: [] });
});
afterEach(() => { cleanup(); window.localStorage.clear(); });

describe("choosing a shop", () => {
  it("what is chosen goes to the server and into the address of the page, and can be taken off again", async () => {
    show();
    expect(await screen.findByText("3 found near Lekki Phase 1", undefined, patient)).toBeTruthy();
    expect(restaurants).toHaveBeenLastCalledWith(NEAR);
    for (const name of ["Open now", "Pickup", "Rating 4+", "Up to 30 min", "Up to 5 km", /average prices/, /higher prices/]) fireEvent.click(chip(name));
    fireEvent.change(sortBy(), { target: { value: "eta" } });
    expect(address()).toBe("?open=now&pickup=yes&rating=4&minutes=30&km=5&price=2&price=3&sort=eta");
    const all = { ...NEAR, open_now: true, pickup: true, min_rating: 4, max_minutes: 30, max_km: 5, price_level: ["2", "3", "4"] };
    await waitFor(() => expect(restaurants).toHaveBeenLastCalledWith({ ...all, sort: "eta" }));
    await waitFor(() => expect(listed()).toEqual(["Jollof Junction", "Suya Lane"])); // nobody has rated the third one yet
    expect(screen.getByText("2 found near Lekki Phase 1")).toBeTruthy();

    for (const name of ["Open now", "Pickup", "Up to 30 min", "Up to 5 km", /average prices/, /higher prices/]) fireEvent.click(chip(name));
    fireEvent.change(sortBy(), { target: { value: "recommended" } });
    expect(address()).toBe("?rating=4");
    await waitFor(() => expect(restaurants).toHaveBeenLastCalledWith({ ...NEAR, min_rating: 4 }));
    expect([isOn("Rating 4+"), isOn("Pickup")]).toEqual([true, false]);
  });

  it("the orders of the list and the prices are the ones the server knows", async () => {
    show();
    await screen.findByText("3 found near Lekki Phase 1", undefined, patient);
    expect([...sortBy().options].map((o) => [o.value, o.text])).toEqual([
      ["recommended", "Recommended"], ["eta", "Soonest"], ["distance", "Nearest"], ["rating", "Best rated"], ["delivery_fee", "Lowest delivery fee"],
    ]);
    fireEvent.click(chip(/low prices/));
    await waitFor(() => expect(restaurants).toHaveBeenLastCalledWith({ ...NEAR, price_level: ["1"] }));
  });

  it("two presses right after each other both count", async () => {
    show();
    await screen.findByText("3 found near Lekki Phase 1", undefined, patient);
    const [rating, km] = [chip("Rating 4+"), chip("Up to 5 km")];
    act(() => { rating.click(); km.click(); }); // the second one before the page was drawn again
    expect(address()).toBe("?rating=4&km=5");
    expect([isOn("Rating 4+"), isOn("Up to 5 km")]).toEqual([true, true]);
  });

  it("a page that is opened again, or from a link, is as its address says, without what it does not know", async () => {
    goTo("?rating=4&sort=eta&price=1&price=9&pickup=maybe&colour=red");
    show();
    await waitFor(() => expect(listed()).toEqual(["Jollof Junction", "Suya Lane"]), patient);
    expect(restaurants).toHaveBeenCalledWith({ ...NEAR, min_rating: 4, price_level: ["1"], sort: "eta" });
    expect(sortBy().value).toBe("eta");
    expect([isOn("Rating 4+"), isOn(/low prices/), isOn("Pickup")]).toEqual([true, true, false]);
  });

  it("a kind of food narrows the list, and its name stands above it", async () => {
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Local food" }, patient));
    await waitFor(() => expect(restaurants).toHaveBeenLastCalledWith({ ...NEAR, category: "local" }));
    expect(screen.getByRole("heading", { level: 2, name: "Local food" })).toBeTruthy();
    fireEvent.change(screen.getByRole("combobox", { name: "Food type" }), { target: { value: "Grills" } });
    await waitFor(() => expect(restaurants).toHaveBeenLastCalledWith({ ...NEAR, category: "local", cuisine: "Grills" }));
    fireEvent.click(screen.getByRole("button", { name: "Local food" }));
    expect(address()).toBe("?cuisine=Grills");
  });

  it("asks again for another address", async () => {
    show();
    fireEvent.change(await screen.findByRole("combobox", { name: "Delivery area: Lekki Phase 1, Lagos" }, patient), { target: { value: "New Haven" } });
    expect(await screen.findByText("3 found near New Haven")).toBeTruthy();
    expect(restaurants).toHaveBeenLastCalledWith({ ...NEAR, lat: 6.44, lng: 7.515, city: "enugu" });
  });

  it("says when no shop fits, and one press takes the filters off, not the order and not the map", async () => {
    restaurants.mockImplementation(async (q) => (q.max_km ? [] : [JOLLOF]));
    goTo("?rating=4&km=5&category=local&sort=eta&view=map");
    show();
    expect(await screen.findByText("No shop fits these filters", undefined, patient)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(address()).toBe("?sort=eta&view=map");
    await waitFor(() => expect(listed()).toEqual(["Jollof Junction"]));
  });

  it("says in the server's words what went wrong, and tries again", async () => {
    restaurants.mockRejectedValue(new ApiError(503, "unavailable", "We are having a problem on our side. Please try again in a moment."));
    show();
    expect(await screen.findByText("We are having a problem on our side. Please try again in a moment.", undefined, patient)).toBeTruthy();
    restaurants.mockResolvedValue([JOLLOF]);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(listed()).toEqual(["Jollof Junction"]));
  });

  it("reads the list again when the page comes back to the front, and keeps it when that fails", async () => {
    const client = show();
    await screen.findByText("3 found near Lekki Phase 1", undefined, patient);
    restaurants.mockResolvedValue([{ ...JOLLOF, is_accepting_orders: false }]);
    act(() => { window.dispatchEvent(new Event("visibilitychange")); });
    await waitFor(() => expect(screen.getAllByText("Not taking orders right now")).toHaveLength(2)); // in the row of the popular ones too
    restaurants.mockRejectedValue(new ApiError(0, "network", "No connection"));
    act(() => { window.dispatchEvent(new Event("visibilitychange")); });
    await waitFor(() => expect(client.getQueryCache().findAll({ queryKey: ["merchants"] }).map((q) => q.state.status)).toEqual(["error"]));
    expect(listed()).toEqual(["Jollof Junction"]);
    expect(screen.queryByText("No connection")).toBeNull();
  });

  it("the restaurants page has the same choices", async () => {
    show(<RestaurantBrowser />);
    fireEvent.click(await screen.findByRole("button", { name: "Grills" }, patient));
    fireEvent.click(chip("Rating 4+"));
    await waitFor(() => expect(restaurants).toHaveBeenLastCalledWith({ ...NEAR, cuisine: "Grills", min_rating: 4 }));
    expect(address()).toBe("?cuisine=Grills&rating=4");
    fireEvent.click(screen.getByRole("button", { name: "All" }));
    expect(address()).toBe("?rating=4");
    await waitFor(() => expect(listed()).toEqual(["Jollof Junction", "Suya Lane"]));
  });
});

describe("the map beside the list", () => {
  it("a tap on a shop brings it to the top of the list; every shop is in the list, also one without a place", async () => {
    show();
    await screen.findByText("3 found near Lekki Phase 1", undefined, patient);
    expect(screen.queryByText(/Map showing/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Map" }));
    expect(address()).toBe("?view=map");
    const map = screen.getByRole("group", { name: "Map showing Lekki Phase 1, Jollof Junction, Suya Lane" });
    expect(screen.getByText("Tap a shop on the map to see it first in the list.")).toBeTruthy();
    expect(listed()).toEqual(["Jollof Junction", "Suya Lane", "Mama Put"]);
    fireEvent.click(within(map).getByRole("button", { name: "Suya Lane" }));
    expect(screen.getByText("Suya Lane is the first one below.")).toBeTruthy();
    expect(listed()).toEqual(["Suya Lane", "Jollof Junction", "Mama Put"]);
    expect(restaurants).toHaveBeenCalledTimes(1); // the same shops, not asked for again
    fireEvent.click(screen.getByRole("button", { name: "List" }));
    expect(address()).toBe("");
    expect(listed()).toEqual(["Jollof Junction", "Suya Lane", "Mama Put"]);
  });

  it("shows only the shops that fit the filters", async () => {
    goTo("?view=map&rating=4");
    show();
    expect(await screen.findByRole("group", { name: "Map showing Lekki Phase 1, Jollof Junction, Suya Lane" }, patient)).toBeTruthy();
    expect(listed()).toEqual(["Jollof Junction", "Suya Lane"]);
  });
});

describe("searching in a service", () => {
  const hit = (id: string, name: string, at: RestaurantCard, is_available = true) => ({
    item: { id, restaurant_id: at.id, name, price_kobo: 550_000, is_available, unit_label: null }, restaurant_id: at.id, restaurant_name: at.name, vertical: "food",
  });

  it("asks with the place and the city of the chosen address, from two letters on, and keeps the words in the address", async () => {
    show();
    await screen.findByText("3 found near Lekki Phase 1", undefined, patient);
    type("j");
    await act(async () => undefined);
    expect(search).not.toHaveBeenCalled();
    search.mockResolvedValue({ items: [hit("jj-party-jollof", "Party Jollof Rice", JOLLOF), hit("mp-jollof", "Jollof & fish", NEW, false)], restaurants: [] });
    type("jollof");
    expect(await screen.findByText("Party Jollof Rice")).toBeTruthy();
    expect(search).toHaveBeenLastCalledWith("jollof", { lat: 6.4478, lng: 3.4723 }, "food", "lagos");
    expect(restaurants).toHaveBeenLastCalledWith({ ...NEAR, q: "jollof" });
    expect(address()).toBe("?q=jollof");
    expect(listed()).toEqual(["Jollof Junction"]);
    expect(screen.getByRole("link", { name: /Party Jollof Rice/ }).getAttribute("href")).toBe("/restaurants/r-jollof-junction?item=jj-party-jollof");
    // What is sold out says so, and leads to the shop without opening it.
    const gone = screen.getByRole("link", { name: /Jollof & fish/ });
    expect(gone.textContent).toContain("Sold out");
    expect(gone.getAttribute("href")).toBe("/restaurants/r-new");
    expect(box().maxLength).toBe(60);
  });

  it("only shows what is sold by a shop that fits the filters", async () => {
    search.mockResolvedValue({ items: [hit("jj-party-jollof", "Party Jollof Rice", JOLLOF), hit("mp-jollof", "Jollof & fish", NEW)], restaurants: [] });
    goTo("?q=jollof");
    show();
    expect(await screen.findByText("Jollof & fish", undefined, patient)).toBeTruthy();
    fireEvent.click(chip("Rating 4+"));
    await waitFor(() => expect(screen.queryByText("Jollof & fish")).toBeNull());
    expect(await screen.findByText("Party Jollof Rice")).toBeTruthy();
  });

  it("says when nothing has that name, and one press takes the words away", async () => {
    show();
    await screen.findByText("3 found near Lekki Phase 1", undefined, patient);
    type("zzz");
    expect(await screen.findByText("None of the restaurants here matches “zzz”")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Clear search" }));
    expect(box().value).toBe("");
    expect(address()).toBe("");
    await waitFor(() => expect(listed()).toHaveLength(3));
  });

  it("a search that fails leaves the shops there, and can be tried again", async () => {
    search.mockRejectedValue(new ApiError(429, "rate_limited", "You are going a little fast. Please wait a moment."));
    goTo("?q=jollof");
    show();
    expect(await screen.findByText("You are going a little fast. Please wait a moment.", undefined, patient)).toBeTruthy();
    await waitFor(() => expect(listed()).toEqual(["Jollof Junction"]));
    search.mockResolvedValue({ items: [hit("jj-party-jollof", "Party Jollof Rice", JOLLOF)], restaurants: [] });
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Party Jollof Rice")).toBeTruthy();
  });

  it("follows a link to the same page with other words", async () => {
    show();
    await screen.findByText("3 found near Lekki Phase 1", undefined, patient);
    type("suya ");
    expect(box().value).toBe("suya "); // the space that is just being typed stays
    act(() => goTo("?q=jollof"));
    expect(box().value).toBe("jollof");
    await waitFor(() => expect(listed()).toEqual(["Jollof Junction"]));
  });
});
