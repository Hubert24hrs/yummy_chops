import type { RestaurantCard } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

/** What the Command Centre → Config closes: pharmacies wait for a licence (ADR-0036). */
let features: Record<string, boolean> | undefined;
let shops: RestaurantCard[] = [];

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), back: vi.fn() }), usePathname: () => "/", useSearchParams: () => new URLSearchParams() }));
vi.mock("next/link", () => ({ default: ({ href, children, ...rest }: { href: string; children: ReactNode }) => <a href={href} {...rest}>{children}</a> }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: null }) }));
vi.mock("next/font/google", () => ({ Nunito: () => ({ variable: "" }), Plus_Jakarta_Sans: () => ({ variable: "" }) }));
vi.mock("@/lib/api", () => ({
  useApi: () => ({}),
  publicApi: {
    catalog: {
      publicConfig: async () => ({ features }),
      categories: async () => [{ id: "pain", name: "Pain relief", emoji: "💊", merchants: 1 }],
      restaurants: async () => shops, search: async () => ({ items: [], restaurants: [] }),
    },
  },
}));

const { VerticalPage } = await import("./vertical-page");
const { Header } = await import("./header");
const { Footer } = await import("./footer");
const { CartProvider } = await import("@/lib/cart");
const { LocationProvider } = await import("@/lib/location");

function show(page: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><LocationProvider><CartProvider>{page}</CartProvider></LocationProvider></QueryClientProvider>);
}
const card = {
  id: "p-1", vertical: "pharmacy", city: "lagos", promotions: [], name: "Admiralty Pharmacy", slug: "ap", description: "", cuisines: ["Vitamins"], tags: [],
  image_url: null, cover_url: null, area: "Lekki", rating: 0, rating_count: 0, price_level: 2, is_open: true, is_accepting_orders: true, is_featured: false,
  next_opening_at: null, distance_km: 2, eta_minutes: 30, delivery_fee_kobo: 90_000, min_order_kobo: 0, supports_delivery: true, supports_pickup: true,
  delivers_to_location: true,
} as RestaurantCard;

afterEach(() => { cleanup(); vi.clearAllMocks(); features = undefined; shops = []; });

describe("a service that is not open yet", () => {
  it("says pharmacies are coming soon instead of an empty shop list", async () => {
    features = { pharmacies: false };
    show(<VerticalPage vertical="pharmacy" />);
    expect(await screen.findByText("Pharmacies are coming soon")).toBeTruthy();
    for (const gone of ["All pharmacies", "No matches nearby", "Pickup", "Clear filters"]) expect(screen.queryByText(gone), gone).toBeNull();
    expect(screen.queryByPlaceholderText("Search in Pharmacy")).toBeNull();
  });

  it("the menus lead there only once it is open", async () => {
    const menus = <><Header /><Footer /></>;
    features = { pharmacies: false };
    show(menus);
    await act(async () => {}); // the answer is there
    expect(screen.getAllByRole("link", { name: "Order Food" })).toHaveLength(2);
    expect(document.body.textContent).not.toMatch(/pharmac|medicine/i);
    cleanup();
    features = { pharmacies: true };
    show(menus);
    const links = await screen.findAllByRole("link", { name: "Pharmacy" });
    expect(links.map((a) => a.getAttribute("href"))).toEqual(["/pharmacy", "/pharmacy"]);
  });

  it("what search engines read of the website offers no medicines", async () => {
    const pages = await Promise.all([import("@/app/layout"), import("@/app/assistant/page"), import("@/app/discover/layout")]);
    for (const { metadata } of pages) {
      expect(JSON.stringify(metadata)).toMatch(/groceries/);
      expect(JSON.stringify(metadata)).not.toMatch(/pharmac|medicine/i);
    }
  });

  it("other services do not mind", async () => {
    features = { pharmacies: false };
    shops = [{ ...card, id: "b-1", vertical: "beauty", name: "Ivie & Oak" }];
    show(<VerticalPage vertical="beauty" />);
    expect((await screen.findAllByText("Ivie & Oak")).length).toBeGreaterThan(0);
    expect(screen.queryByText(/coming soon/)).toBeNull();
  });

  it("no shop near the customer is not a matter of filters", async () => {
    features = { pharmacies: true };
    show(<VerticalPage vertical="pharmacy" />);
    expect(await screen.findByText("No pharmacies near you yet")).toBeTruthy();
    expect(screen.queryByText("Clear filters")).toBeNull();
  });
});
