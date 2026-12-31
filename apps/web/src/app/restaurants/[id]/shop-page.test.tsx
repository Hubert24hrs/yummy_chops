import type { MenuItem, RestaurantDetail } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

type Card = RestaurantDetail["restaurant"];
const restaurant = vi.fn<(id: string) => Promise<RestaurantDetail>>();
const restaurants = vi.fn<(q: { ids: string; lat: number }) => Promise<Card[]>>();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), usePathname: () => "/restaurants/r-suya" }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: null }) }));
vi.mock("@/lib/api", () => ({ useApi: () => ({}), publicApi: { catalog: { restaurant: (id: string) => restaurant(id), restaurants, areas: async () => [] } } }));

const { ShopPage } = await import("./shop-page");
const { CartProvider } = await import("@/lib/cart");
const { LocationProvider } = await import("@/lib/location");

const item = (over: Partial<MenuItem> = {}): MenuItem => ({
  id: "suya", restaurant_id: "r-suya", category_id: "c1", name: "Beef Suya", description: "", price_kobo: 450_000, image_url: null, kind: "main", tags: [],
  dietary: [], allergens: [], serves: 1, spice_level: 0, is_available: true, is_active: true, popularity: 10, option_group_ids: [], prep_minutes: 15,
  position: 0, ...over,
});
const detail = (shop: Partial<Card> = {}, items = [item()]): RestaurantDetail => ({
  restaurant: {
    id: "r-suya", vertical: "food", city: "lagos", promotions: [], name: "Suya Lane", slug: "suya-lane", description: "", cuisines: [], tags: [],
    image_url: null, cover_url: null, area: "Victoria Island", rating: 4.8, rating_count: 10, price_level: 2, is_open: true, is_accepting_orders: true,
    is_featured: false, next_opening_at: null, distance_km: null, eta_minutes: null, delivery_fee_kobo: null, min_order_kobo: 0, supports_delivery: true,
    supports_pickup: true, delivers_to_location: null, ...shop,
  },
  address: "1 Adeola Odeku St", location: { lat: 6.43, lng: 3.42 }, opening_hours: {} as RestaurantDetail["opening_hours"], avg_prep_minutes: 15,
  sections: [{ category: { id: "c1", name: "Suya & grills", position: 0 }, items }], option_groups: {},
});

function show(read: RestaurantDetail, openItemId?: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 30_000 } } });
  render(
    <QueryClientProvider client={client}>
      <LocationProvider><CartProvider><ShopPage read={{ detail: read, at: Date.now() }} openItemId={openItemId} /></CartProvider></LocationProvider>
    </QueryClientProvider>,
  );
}
const dish = () => screen.getByRole<HTMLButtonElement>("button", { name: /Beef Suya/ });
const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

beforeAll(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
});
beforeEach(() => { vi.useFakeTimers({ now: new Date("2026-12-26T12:30:00Z") }); restaurant.mockReset(); restaurants.mockReset().mockResolvedValue([]); });
afterEach(() => { cleanup(); vi.useRealTimers(); window.localStorage.clear(); });

describe("a shop's page", () => {
  it("says that a shop makes a pause and until when, and does not call it closed", () => {
    show(detail({ is_accepting_orders: false, paused_until: "2026-12-26T13:30:00Z" }), "suya");
    expect(screen.getByRole("status").textContent).toBe("Not taking orders right now, back at 2:30 PM");
    expect(document.body.textContent).not.toMatch(/closed/i);
    expect(dish().disabled).toBe(true);
    expect(document.querySelector("dialog[open]")).toBeNull(); // nor does a link to a dish open it
  });

  it("says when a closed shop opens", () => {
    show(detail({ is_open: false, next_opening_at: "2026-12-27T07:00:00Z" }));
    expect(screen.getByRole("status").textContent).toBe("Closed · opens 8:00 AM");
    expect(dish().disabled).toBe(true);
  });

  it("shows the rating as the lists do, with how many people gave one", () => {
    const rating = () => screen.getByText("Rating").parentElement!.textContent;
    show(detail({ rating: 4.7, rating_count: 1241 }));
    expect(rating()).toBe("Rating94% · 1,241 ratings");
    cleanup();
    show(detail({ rating: 5, rating_count: 1 }));
    expect(rating()).toBe("Rating100% · 1 rating");
    cleanup();
    show(detail({ rating: 0, rating_count: 0 }));
    expect(rating()).toBe("RatingNew, no ratings yet");
  });

  it("says what the delivery costs and how long it takes to the chosen place, as the lists do", async () => {
    window.localStorage.setItem("gudmeal.area.v1", "Yaba");
    const near = { delivery_fee_kobo: 170_000, eta_minutes: 27, delivers_to_location: true };
    const delivery = async () => { await wait(10); return screen.queryByText("Delivery")?.parentElement!.textContent; };
    restaurants.mockResolvedValue([detail(near).restaurant]);
    show(detail());
    expect(await delivery()).toBe("Delivery₦1,700 delivery · 27 min to Yaba");
    expect(restaurants).toHaveBeenLastCalledWith(expect.objectContaining({ ids: "r-suya", lat: 6.5095 }));
    cleanup();

    show(detail({ is_open: false })); // nobody brings it in 27 minutes
    expect(await delivery()).toBe("Delivery₦1,700 delivery to Yaba");
    cleanup();

    restaurants.mockResolvedValue([detail({ ...near, delivery_fee_kobo: null, delivers_to_location: false }).restaurant]);
    show(detail());
    expect(await delivery()).toBe("DeliveryPickup only for Yaba");
    cleanup();

    restaurants.mockResolvedValue([]); // too far away for the server to say anything
    show(detail());
    expect(await delivery()).toBeUndefined();
  });

  it("has every offer in full, each with its code to copy", () => {
    show(detail({ promotions: [{ code: "SUYA10", label: "10% off suya" }, { code: "FREERIDE", label: "Free delivery" }] }));
    const offers = screen.getByRole("list", { name: "Offers" });
    expect([...offers.querySelectorAll("p")].map((p) => p.textContent)).toEqual(["10% off suya. Type SUYA10 at checkout.", "Free delivery. Type FREERIDE at checkout."]);
    expect(screen.getAllByRole("button", { name: "Copy code" })).toHaveLength(2);
    expect(offers.querySelector("a")).toBeNull(); // they are here already
    cleanup();
    show(detail());
    expect(screen.queryByRole("list", { name: "Offers" })).toBeNull();
  });

  it("offers to order with friends only as long as our team has that switched on", async () => {
    restaurant.mockResolvedValue({ ...detail(), group_orders: false });
    show({ ...detail(), group_orders: true });
    expect(screen.getByRole("button", { name: "Order with friends" })).toBeTruthy();
    await wait(121_000);
    expect(screen.queryByRole("button", { name: "Order with friends" })).toBeNull();
  });

  it("reads the menu again every two minutes: what is sold out can't be chosen any more", async () => {
    restaurant.mockResolvedValue(detail({}, [item({ is_available: false })]));
    show(detail());
    expect(screen.getByRole("status").textContent).toBe("Open now");
    expect(dish().disabled).toBe(false);
    await wait(119_000);
    expect(restaurant).not.toHaveBeenCalled(); // it was drawn just now
    await wait(2_000);
    expect(restaurant).toHaveBeenCalledWith("r-suya");
    expect(dish().textContent).toContain("Sold out");
    expect(dish().disabled).toBe(true);
  });

  it("reads it again as soon as somebody comes back to the page, and keeps it when that fails", async () => {
    restaurant.mockResolvedValue(detail({ is_accepting_orders: false }));
    show(detail());
    await act(async () => { window.dispatchEvent(new Event("visibilitychange")); await vi.advanceTimersByTimeAsync(10); });
    expect(screen.getByRole("status").textContent).toBe("Not taking orders right now");
    restaurant.mockRejectedValue(new Error("offline"));
    await act(async () => { window.dispatchEvent(new Event("visibilitychange")); await vi.advanceTimersByTimeAsync(10); });
    expect(restaurant).toHaveBeenCalledTimes(2);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toContain("Suya Lane");
    expect(dish()).toBeTruthy();
  });

  it("brings the news into a dish that is open", async () => {
    restaurant.mockResolvedValue(detail({}, [item({ stock_left: 2 })]));
    show(detail(), "suya");
    expect(document.querySelector("dialog[open]")).not.toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Add one Beef Suya" }));
    fireEvent.click(screen.getByRole("button", { name: "Add one Beef Suya" }));
    expect(screen.getByRole("button", { name: "Add to cart · ₦13,500" })).toBeTruthy();
    await wait(121_000);
    expect(document.querySelector("dialog[open]")!.textContent).toContain("Only 2 left");
    expect(screen.getByRole("button", { name: "Add to cart · ₦9,000" })).toBeTruthy();
  });
});
