import type { RestaurantCard } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

/** What the Command Centre → Config closes: pharmacies and adding money to the wallet wait for a licence (ADR-0036). */
let features: Record<string, boolean> | undefined;
let shops: RestaurantCard[] = [];
const wallet = { get: vi.fn(), topUp: vi.fn() };
const restaurants = vi.fn(async (q: { category?: string }) => (q.category ? [] : shops));

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), back: vi.fn() }), usePathname: () => "/", useSearchParams: () => new URLSearchParams() }));
vi.mock("next/link", () => ({ default: ({ href, children, ...rest }: { href: string; children: ReactNode }) => <a href={href} {...rest}>{children}</a> }));
vi.mock("@/lib/api", () => ({
  useApi: () => ({ wallet }),
  publicApi: {
    catalog: {
      publicConfig: async () => ({ features }),
      categories: async () => [{ id: "pain", name: "Pain relief", emoji: "💊", merchants: 1 }],
      restaurants, search: async () => ({ items: [], restaurants: [] }),
    },
  },
}));

const { VerticalPage } = await import("./vertical-page");
const { WalletView } = await import("@/app/wallet/wallet-view");
const { LocationProvider } = await import("@/lib/location");

function show(page: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><LocationProvider>{page}</LocationProvider></QueryClientProvider>);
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

  it("filters that leave nothing can be cleared", async () => {
    shops = [card];
    show(<VerticalPage vertical="pharmacy" />);
    expect((await screen.findAllByText("Admiralty Pharmacy")).length).toBeGreaterThan(0);
    fireEvent.click(await screen.findByRole("button", { name: /Pain relief/ }));
    expect(await screen.findByText("No matches nearby")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect((await screen.findAllByText("Admiralty Pharmacy")).length).toBeGreaterThan(0);
  });
});

describe("the wallet while nobody can add money", () => {
  const overview = (topups?: boolean) => ({
    balance_kobo: 120_000, currency: "NGN", enabled: true, topups, refund_to_wallet: false, transactions: [], seller: null,
    limits: { min_topup_kobo: 50_000, max_topup_kobo: 10_000_000, max_balance_kobo: 30_000_000 },
  });

  it("shows the balance and what it is for, without a form that would be refused", async () => {
    wallet.get.mockResolvedValue(overview(false));
    show(<WalletView />);
    expect(await screen.findByText("₦1,200")).toBeTruthy();
    expect(screen.getByText(/can't add money yet/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Top up/ })).toBeNull();
    expect(screen.queryByText(/Top up/)).toBeNull();
  });

  it("offers the top-up when it is open, also on a server that does not say", async () => {
    for (const open of [true, undefined]) {
      wallet.get.mockResolvedValue(overview(open));
      show(<WalletView />);
      await waitFor(() => expect(screen.getByRole("button", { name: /Top up/ })).toBeTruthy());
      cleanup();
    }
  });
});
