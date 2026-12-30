import type { RestaurantCard } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), back: vi.fn(), replace: vi.fn() }),
  usePathname: () => "/",
  useSearchParams: () => new URLSearchParams(),
}));

const card = (over: Partial<RestaurantCard>): RestaurantCard => ({
  id: "r1", vertical: "food", city: "lagos", promotions: [], name: "Jollof Junction", slug: "jj", description: "",
  cuisines: ["Nigerian"], tags: [], image_url: null, cover_url: null, area: "Lekki", rating: 4.7, rating_count: 100,
  price_level: 2, is_open: true, is_accepting_orders: true, is_featured: false, next_opening_at: null, distance_km: 2,
  eta_minutes: 30, delivery_fee_kobo: 90_000, min_order_kobo: 0, supports_delivery: true, supports_pickup: true,
  delivers_to_location: true, ...over,
});

/** "shops" on a normal day, "none" on the first day, "down" when the server does not answer. */
let server: "shops" | "none" | "down" = "shops";
vi.mock("@/lib/server-api", () => ({
  safe: async <T,>(p: Promise<T>) => (server === "down" ? { data: null, error: "Unavailable" } : { data: await p, error: null }),
  serverApi: {
    catalog: {
      restaurants: async ({ vertical }: { vertical: string }) =>
        server !== "shops" ? [] : ({
          food: [card({ id: "r-jj", promotions: [{ code: "JOLLOF20", label: "20% off at Jollof Junction" }] })],
          beauty: [card({ id: "b-ivie", vertical: "beauty", name: "Ivie & Oak Beauty", delivery_fee_kobo: 170_000 })],
          pharmacy: [card({ id: "p-1", vertical: "pharmacy", name: "Lekki Health Pharmacy" })],
          grocery: [card({ id: "g-1", vertical: "grocery", name: "Admiralty Fresh Mart" })],
          market: [card({ id: "m-1", vertical: "market", name: "Lekki Market Shopper" })],
        })[vertical] ?? [],
    },
  },
}));

type Query = { vertical: string; city: string; lat: number; limit: number };
/** What the browser hears about the chosen address. By itself it is still waiting. */
const near = vi.fn((_q: Query): Promise<RestaurantCard[]> => new Promise(() => undefined));
vi.mock("@/lib/api", () => ({ useApi: () => ({}), publicApi: { catalog: { restaurants: near, areas: async () => [] } } }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: null }) }));

const { default: HomePage } = await import("./page");
const { LocationProvider } = await import("@/lib/location");
const show = async () => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><LocationProvider>{await HomePage()}</LocationProvider></QueryClientProvider>,
);

describe("website home", () => {
  afterEach(() => { cleanup(); near.mockReset().mockImplementation(() => new Promise(() => undefined)); window.localStorage.clear(); });

  it("is minimal like the app: the area, the six services and the picks, nothing else", async () => {
    await show();
    for (const [name, href] of [["Order Food", "/food"], ["Pharmacy", "/pharmacy"], ["Beauty & Skin Care", "/beauty"],
      ["Shop & Groceries", "/groceries"], ["Buy Foodstuff", "/foodstuff"], ["Package Delivery", "/send"]]) {
      expect(screen.getByRole("link", { name }).getAttribute("href")).toBe(href);
    }
    // While pharmacies wait for their licence, their page says "coming soon", and the title offers no medicines.
    expect(screen.getByRole("heading", { level: 1 }).textContent).not.toMatch(/pharmac|medicine/i);
    expect(screen.getByText("These are for you")).toBeTruthy();
    // One shop of each kind among the picks, so people find the newer services from the home page too.
    for (const shop of ["Ivie & Oak Beauty", "Lekki Health Pharmacy", "Admiralty Fresh Mart", "Lekki Market Shopper"]) {
      expect(screen.getByText(shop), shop).toBeTruthy();
    }
    expect(screen.getByText("Promo")).toBeTruthy(); // the deal is a tag on the shop's tile
    expect(screen.getByText("Code: JOLLOF20")).toBeTruthy(); // nobody gets it without the code
    expect(screen.getByText("₦1,700 delivery")).toBeTruthy(); // not only an amount: that reads like the price of the food
    for (const gone of ["Ask Yummy", "Send a package", "Yummy plans to your budget", "Transparent, safe payments",
      "Live tracking to your door", "Sell on Yummy Chops. Ride with Yummy Chops.", "Supplements & Skin Care", "Market Shopping"]) {
      expect(screen.queryByText(gone), gone).toBeNull();
    }
  });

  it("shows what is near the chosen address: nobody in Enugu sees shops that can't deliver to them", async () => {
    window.localStorage.setItem("gudmeal.area.v1", "Independence Layout");
    let answer = (_shops: RestaurantCard[]) => {};
    near.mockImplementation(({ vertical }) => (vertical === "food" ? new Promise((done) => { answer = done; }) : Promise.resolve([])));
    await show();
    await waitFor(() => expect(near.mock.calls.filter(([q]) => q.city === "enugu").map(([q]) => [q.vertical, q.limit, q.lat])).toEqual([
      ["food", 6, 6.4473], ["pharmacy", 1, 6.4473], ["grocery", 1, 6.4473], ["market", 1, 6.4473], ["beauty", 3, 6.4473],
    ]));
    expect(screen.queryByText("Jollof Junction")).toBeNull(); // Lagos, while the answer is on its way
    answer([
      card({ id: "e-1", name: "Closed Kitchen", is_open: false }), card({ id: "e-2", name: "Coal City Kitchen", city: "enugu" }),
      card({ id: "e-3", name: "Nsukka Pepper", city: "enugu", is_featured: true }),
    ]);
    expect((await screen.findByText("Nsukka Pepper")).compareDocumentPosition(screen.getByText("Coal City Kitchen"))).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(screen.queryByText("Closed Kitchen")).toBeNull();
    expect(screen.queryByText("Jollof Junction")).toBeNull();
  });

  it("keeps the shops of Lagos there until it knows better, also when that answer never comes", async () => {
    near.mockRejectedValue(new Error("no connection"));
    await show();
    expect(screen.getByText("Jollof Junction")).toBeTruthy();
    await waitFor(() => expect(near).toHaveBeenCalledTimes(5));
    expect(screen.getByText("Jollof Junction")).toBeTruthy();
  });

  it("says why there are no picks: no partners yet, or a server that does not answer", async () => {
    server = "none";
    near.mockResolvedValue([]);
    await show();
    expect(await screen.findByText("We are adding our first partners in Lagos. Please check back soon.")).toBeTruthy();
    cleanup();
    server = "down";
    near.mockRejectedValue(new Error("no connection"));
    await show();
    expect(await screen.findByText(/loading slowly/)).toBeTruthy();
    server = "shops";
  });
});
