import { ApiError, type RestaurantCard } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const restaurants = vi.fn<(q: unknown) => Promise<RestaurantCard[]>>();
const search = vi.fn<(...asked: unknown[]) => Promise<unknown>>();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), useSearchParams: () => new URLSearchParams(window.location.search) }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: null }) }));
vi.mock("@/lib/api", () => ({
  useApi: () => ({}),
  publicApi: { catalog: { discover: async () => ({ sections: [] }), restaurants: (q: unknown) => restaurants(q), search: (...asked: unknown[]) => search(...asked) } },
}));

const { default: DiscoverPage } = await import("./page");
const { LocationProvider } = await import("@/lib/location");

const shop = (id: string, name: string, over: Partial<RestaurantCard> = {}) => ({
  id, vertical: "food", city: "lagos", name, slug: id, description: "", cuisines: ["Nigerian"], tags: [], image_url: null, cover_url: null, area: "Lekki",
  rating: 4.7, rating_count: 1240, price_level: 2, is_open: true, is_accepting_orders: true, is_featured: false, next_opening_at: null, distance_km: 2,
  eta_minutes: 30, delivery_fee_kobo: 90_000, min_order_kobo: 0, supports_delivery: true, supports_pickup: true, delivers_to_location: true, promotions: [], ...over,
}) as RestaurantCard;
const JOLLOF = shop("r-jollof", "Jollof Junction");
const hit = (id: string, name: string, at: RestaurantCard, over = {}) => ({
  item: { id, restaurant_id: at.id, name, price_kobo: 550_000, is_available: true, unit_label: null, ...over }, restaurant_id: at.id, restaurant_name: at.name, vertical: at.vertical,
});
const patient = { timeout: 8000 };

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><LocationProvider><DiscoverPage /></LocationProvider></QueryClientProvider>);
}
const type = (value: string) => fireEvent.change(screen.getByRole("searchbox", { name: "Search Yummy Chops" }), { target: { value } });
const shops = () => screen.getAllByRole("link").map((a) => a.querySelector("p")?.textContent);

beforeEach(() => {
  window.history.replaceState(null, "", "/discover");
  restaurants.mockReset().mockResolvedValue([JOLLOF]);
  search.mockReset().mockResolvedValue({ items: [], restaurants: [] });
});
afterEach(cleanup);

describe("most in demand", () => {
  it("has the shops of every service near the address, those that take orders now first, and says why one does not", async () => {
    vi.useFakeTimers({ now: new Date("2026-12-26T12:30:00Z"), toFake: ["Date"] });
    try {
      restaurants.mockResolvedValue([
        shop("r-suya", "Suya Lane", { rating: 4.8, rating_count: 2031, is_accepting_orders: false, paused_until: "2026-12-26T13:30:00Z" }),
        shop("p-care", "Care Pharmacy", { vertical: "pharmacy", rating_count: 300 }),
        shop("r-buka", "Night Buka", { rating_count: 1900, is_open: false, next_opening_at: "2026-12-27T07:00:00Z" }),
        JOLLOF,
      ]);
      show();
      const paused = await screen.findByText("Not taking orders right now, back at 2:30 PM", undefined, patient);
      expect(paused.closest("a")!.textContent).not.toMatch(/closed/i);
      expect(screen.getByText("Closed · opens 8:00 AM").closest("a")!.getAttribute("href")).toBe("/restaurants/r-buka");
      expect(shops()).toEqual(["Jollof Junction", "Care Pharmacy", "Suya Lane", "Night Buka"]);
      expect(screen.getByText("Pharmacy")).toBeTruthy(); // what kind of shop it is, when it is not food
      expect(restaurants).toHaveBeenCalledWith({ lat: 6.4478, lng: 3.4723, city: "lagos", sort: "rating", vertical: "all", limit: 100 });
    } finally {
      vi.useRealTimers();
    }
  });

  it("says when there is no shop near, and what went wrong", async () => {
    restaurants.mockRejectedValueOnce(new ApiError(503, "unavailable", "The shops can't be read right now."));
    show();
    expect(await screen.findByText("The shops can't be read right now.", undefined, patient)).toBeTruthy();
    restaurants.mockResolvedValue([]);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("No shops near you yet")).toBeTruthy();
  });
});

describe("the search on Discover", () => {
  it("finds shops and things of every service near the address, and says what is sold out", async () => {
    const pharmacy = shop("p-care", "Care Pharmacy", { vertical: "pharmacy" });
    search.mockResolvedValue({ restaurants: [pharmacy], items: [hit("i1", "Party Jollof Rice", JOLLOF), hit("i2", "Paracetamol", pharmacy, { is_available: false, unit_label: "500 mg" })] });
    show();
    expect(await screen.findByText("Jollof Junction", undefined, patient)).toBeTruthy();
    type("pa");
    const things = await screen.findByRole("heading", { name: "Dishes and products" });
    expect(search).toHaveBeenCalledWith("pa", { lat: 6.4478, lng: 3.4723 }, undefined, "lagos");
    expect(screen.getByRole("heading", { name: "Shops" })).toBeTruthy();
    expect(screen.queryByText("Most in demand")).toBeNull();
    const rows = within(things.parentElement!.nextElementSibling as HTMLElement).getAllByRole("link");
    expect(rows.map((a) => [a.getAttribute("href"), a.textContent])).toEqual([
      ["/restaurants/r-jollof?item=i1", "Party Jollof RiceJollof Junction₦5,500"],
      ["/restaurants/p-care", "Paracetamol · 500 mgCare Pharmacy₦5,500Sold out"],
    ]);
    expect(window.location.search).toBe("?q=pa");
    type("");
    expect(await screen.findByText("Most in demand")).toBeTruthy();
    expect(window.location.search).toBe("");
  });

  it("is still there when somebody comes back from a shop, and says when nothing was found", async () => {
    window.history.replaceState(null, "", "/discover?q=zzz");
    show();
    expect(await screen.findByText("Nothing found for “zzz”", undefined, patient)).toBeTruthy();
    expect(screen.getByRole<HTMLInputElement>("searchbox").value).toBe("zzz");
    expect(restaurants).not.toHaveBeenCalled();
  });

  it("says what went wrong and tries again", async () => {
    search.mockRejectedValueOnce(new ApiError(503, "unavailable", "The search is not there right now."));
    window.history.replaceState(null, "", "/discover?q=jollof");
    show();
    expect(await screen.findByText("The search is not there right now.", undefined, patient)).toBeTruthy();
    search.mockResolvedValue({ restaurants: [JOLLOF], items: [] });
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.getByText("Jollof Junction")).toBeTruthy());
    expect(screen.queryByText("Dishes and products")).toBeNull();
  });
});
