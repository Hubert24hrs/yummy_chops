import { ApiError, type CustomerProfile, type RestaurantCard } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const auth = { user: { uid: "ada" }, sessionEnded: false, guestError: null, retryGuest: vi.fn() };
const restaurants = vi.fn<(q: Record<string, unknown>) => Promise<RestaurantCard[]>>();
let liked: string[] | undefined;
const profile = () => ({ uid: "ada", favourite_restaurant_ids: liked }) as unknown as CustomerProfile;
const api = {
  me: {
    profile: vi.fn(async () => profile()),
    setFavourite: vi.fn(async (id: string, on: boolean) => { liked = on ? [id, ...(liked ?? [])] : liked!.filter((x) => x !== id); return profile(); }),
  },
};
vi.mock("@/lib/auth", () => ({ useAuth: () => auth }));
vi.mock("@/lib/api", () => ({ useApi: () => api, publicApi: { catalog: { restaurants: (q: Record<string, unknown>) => restaurants(q) } } }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

const { default: FavouritesPage } = await import("./page");
const { LocationProvider } = await import("@/lib/location");

const shop = (id: string, name: string, over: Partial<RestaurantCard> = {}) => ({
  id, vertical: "food", city: "lagos", name, slug: id, description: "", cuisines: ["Nigerian"], tags: [], image_url: null, cover_url: null, area: "Lekki",
  rating: 4.7, rating_count: 100, price_level: 2, is_open: true, is_accepting_orders: true, is_featured: false, next_opening_at: null, distance_km: 2,
  eta_minutes: 30, delivery_fee_kobo: 90_000, min_order_kobo: 0, supports_delivery: true, supports_pickup: true, delivers_to_location: true, promotions: [], ...over,
}) as RestaurantCard;
const JOLLOF = shop("r-jollof", "Jollof Junction"), BEAUTY = shop("b-ivie", "Ivie & Oak", { vertical: "beauty" });
const ENUGU = shop("r-abacha", "Abacha House", { city: "enugu", distance_km: null, eta_minutes: null, delivery_fee_kobo: null });

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><LocationProvider><FavouritesPage /></LocationProvider></QueryClientProvider>);
  return client;
}
const shops = () => screen.queryAllByRole("heading", { level: 3 }).map((h) => h.textContent);
const patient = { timeout: 8000 };

beforeEach(() => {
  liked = ["r-jollof", "b-ivie"];
  restaurants.mockReset().mockImplementation(async (q) => {
    const there = [JOLLOF, BEAUTY, ENUGU].filter((s) => String(q.ids).split(",").includes(s.id));
    return q.lat === undefined ? there : there.filter((s) => s.city === "lagos"); // with a place, the server leaves out what is too far away
  });
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("the favourites", () => {
  it("are the shops of every kind that have a heart, near the chosen address", async () => {
    show();
    await waitFor(() => expect(shops()).toEqual(["Jollof Junction", "Ivie & Oak"]), patient);
    expect(restaurants.mock.calls).toEqual([[{ vertical: "all", ids: "b-ivie,r-jollof", limit: 100, lat: 6.4478, lng: 3.4723 }]]);
    expect(screen.queryByText(/Too far/)).toBeNull();
  });

  it("a shop in another city is still one, and says that it is too far", async () => {
    liked = ["r-abacha", "r-jollof"];
    show();
    expect(await screen.findByRole("heading", { name: "Too far from Lekki Phase 1" }, patient)).toBeTruthy();
    expect(shops()).toEqual(["Jollof Junction", "Abacha House"]);
    expect(restaurants).toHaveBeenLastCalledWith({ vertical: "all", ids: "r-abacha", limit: 100 });
  });

  it("one that loses its heart stays until the page is left, so a wrong press can be put right", async () => {
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Remove Jollof Junction from favourites" }, patient));
    fireEvent.click(await screen.findByRole("button", { name: "Add Jollof Junction to favourites" }));
    expect(await screen.findByRole("button", { name: "Remove Jollof Junction from favourites" })).toBeTruthy();
    expect(shops()).toEqual(["Jollof Junction", "Ivie & Oak"]);
    expect(restaurants).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "Remove Jollof Junction from favourites" }));
    await waitFor(() => expect(liked).toEqual(["b-ivie"]));
    cleanup();
    show();
    await waitFor(() => expect(shops()).toEqual(["Ivie & Oak"]), patient);
  });

  it("says how to get one when there is none, also for an account from before there were favourites", async () => {
    for (const none of [[], undefined]) {
      liked = none;
      show();
      expect(await screen.findByText("No favourites yet", undefined, patient)).toBeTruthy();
      expect(screen.getByRole("link", { name: "Find a shop" }).getAttribute("href")).toBe("/restaurants");
      expect(restaurants).not.toHaveBeenCalled();
      cleanup();
    }
  });

  it("says when none of them is here at the moment", async () => {
    liked = ["r-gone"];
    show();
    expect(await screen.findByText("None of your favourites is here right now", undefined, patient)).toBeTruthy();
  });

  it("say what went wrong, and can be asked for again", async () => {
    api.me.profile.mockRejectedValueOnce(new ApiError(503, "unavailable", "Your account can't be read right now."));
    show();
    expect(await screen.findByText("Your account can't be read right now.", undefined, patient)).toBeTruthy();
    restaurants.mockRejectedValueOnce(new ApiError(503, "unavailable", "The shops can't be read right now."));
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("The shops can't be read right now.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(shops()).toEqual(["Jollof Junction", "Ivie & Oak"]));
  });
});
