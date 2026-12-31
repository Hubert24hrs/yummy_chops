import { ApiError, type CustomerProfile, type RestaurantCard } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const auth = { user: { uid: "ada", isAnonymous: false } as object | null };
const api = { me: { profile: vi.fn<() => Promise<CustomerProfile>>(), setFavourite: vi.fn<(id: string, favourite: boolean) => Promise<CustomerProfile>>() } };
vi.mock("@/lib/auth", () => ({ useAuth: () => auth }));
vi.mock("@/lib/api", () => ({ useApi: () => api }));

const { MerchantCard } = await import("./storefront");
const { RestaurantCard: ShopCard } = await import("./restaurant-card");

const shop = (id: string, name: string) => ({
  id, vertical: "food", city: "lagos", name, slug: id, description: "", cuisines: ["Nigerian"], tags: [], image_url: null, cover_url: null, area: "Lekki",
  rating: 4.7, rating_count: 100, price_level: 2, is_open: true, is_accepting_orders: true, is_featured: false, next_opening_at: null, distance_km: 2,
  eta_minutes: 30, delivery_fee_kobo: 90_000, min_order_kobo: 0, supports_delivery: true, supports_pickup: true, delivers_to_location: true, promotions: [],
}) as RestaurantCard;
const JOLLOF = shop("r-jollof", "Jollof Junction"), SUYA = shop("r-suya", "Suya Lane");
const profile = (...favourite_restaurant_ids: string[]) => ({ uid: "ada", favourite_restaurant_ids }) as unknown as CustomerProfile;

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 30_000 } } });
  render(<QueryClientProvider client={client}><MerchantCard card={JOLLOF} /><ShopCard card={SUYA} /></QueryClientProvider>);
  return client;
}
const heart = (name: string) => screen.findByRole("button", { name });
/** An answer that comes when the test says so. */
function later<T>() {
  let answer!: (value: T) => void;
  return { promise: new Promise<T>((resolve) => { answer = resolve; }), answer };
}

beforeEach(() => {
  auth.user = { uid: "ada", isAnonymous: false };
  api.me.profile.mockReset().mockResolvedValue(profile("r-suya"));
  api.me.setFavourite.mockReset().mockImplementation(async (id, on) => profile(...(on ? [id] : [])));
});
afterEach(cleanup);

describe("the heart of a shop", () => {
  it("shows what the account has, and is saved there once, also when it is pressed twice", async () => {
    const client = show();
    expect(await heart("Remove Suya Lane from favourites")).toBeTruthy(); // given on another phone, perhaps
    const saving = later<CustomerProfile>();
    api.me.setFavourite.mockReturnValueOnce(saving.promise);
    const add = await heart("Add Jollof Junction to favourites");
    expect(add.closest("a")).toBeNull(); // beside the link to the shop, not in it
    act(() => { add.click(); add.click(); });
    expect(await heart("Remove Jollof Junction from favourites")).toBeTruthy(); // at once, not after the answer
    expect(api.me.setFavourite.mock.calls).toEqual([["r-jollof", true]]);
    await act(async () => saving.answer(profile("r-jollof", "r-suya")));
    expect(client.getQueryData<CustomerProfile>(["profile"])!.favourite_restaurant_ids).toEqual(["r-jollof", "r-suya"]);
    expect(await heart("Remove Jollof Junction from favourites")).toBeTruthy();
  });

  it("can be taken off again", async () => {
    show();
    fireEvent.click(await heart("Remove Suya Lane from favourites"));
    expect(await heart("Add Suya Lane to favourites")).toBeTruthy();
    await waitFor(() => expect(api.me.setFavourite.mock.calls).toEqual([["r-suya", false]]));
  });

  it("goes back when it could not be saved, and says why", async () => {
    api.me.setFavourite.mockRejectedValue(new ApiError(404, "not_found", "We don't know this shop"));
    show();
    fireEvent.click(await heart("Add Jollof Junction to favourites"));
    expect((await screen.findByRole("alert")).textContent).toBe("We don't know this shop");
    expect(await heart("Add Jollof Junction to favourites")).toBeTruthy();
  });

  it("two hearts right after each other are both kept, whichever answer comes first", async () => {
    const first = later<CustomerProfile>(), second = later<CustomerProfile>();
    api.me.setFavourite.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
    const client = show();
    fireEvent.click(await heart("Add Jollof Junction to favourites"));
    fireEvent.click(await heart("Remove Suya Lane from favourites"));
    await waitFor(() => expect(api.me.setFavourite).toHaveBeenCalledTimes(2));
    await act(async () => second.answer(profile("r-jollof")));
    await act(async () => first.answer(profile("r-jollof", "r-suya"))); // it was written before the second one
    expect(client.getQueryData<CustomerProfile>(["profile"])!.favourite_restaurant_ids).toEqual(["r-jollof"]);
  });

  it("is a new reason for \"For you\" on Discover", async () => {
    const client = show();
    client.setQueryData(["discover-dishes", "Lekki Phase 1", "ada"], { sections: [] });
    fireEvent.click(await heart("Add Jollof Junction to favourites"));
    await waitFor(() => expect(client.getQueryState(["discover-dishes", "Lekki Phase 1", "ada"])!.isInvalidated).toBe(true));
  });

  it("works for a profile from before there were favourites, and for a guest", async () => {
    auth.user = { uid: "guest", isAnonymous: true };
    api.me.profile.mockResolvedValue({ uid: "guest" } as CustomerProfile);
    show();
    fireEvent.click(await heart("Add Jollof Junction to favourites"));
    expect(await heart("Remove Jollof Junction from favourites")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Add Suya Lane to favourites" })).toBeTruthy();
  });

  it("is not there while it could not be kept: nobody is signed in yet, or the account could not be read", async () => {
    auth.user = null;
    show();
    expect(api.me.profile).not.toHaveBeenCalled();
    expect(screen.queryByRole("button")).toBeNull();
    cleanup();
    auth.user = { uid: "ada" };
    api.me.profile.mockRejectedValue(new ApiError(503, "unavailable", "Not now"));
    const client = show();
    await waitFor(() => expect(client.getQueryState(["profile"])!.status).toBe("error"));
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getAllByRole("link")).toHaveLength(2); // the shops themselves are not affected
  });
});
