import type { GeoPoint, QuoteRequest } from "@gudmeal/api-client";
import type { MapPin } from "@gudmeal/ui";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

/** With real map tiles the pin can be moved (the drawn map has no streets to move it on). */
vi.mock("@/lib/maps", () => ({ GOOGLE_MAPS_BROWSER_KEY: "test-key" }));
let drop: GeoPoint = { lat: 0, lng: 0 };
vi.mock("@gudmeal/ui", async (original) => ({
  ...(await original<object>()),
  MapView: ({ pins, onPinMoved }: { pins: MapPin[]; onPinMoved?: (point: GeoPoint) => void }) => (
    <div data-testid={onPinMoved ? "map-to-move" : "map"}>
      {JSON.stringify(pins[0]!.point)}
      {onPinMoved && <button onClick={() => onPinMoved(drop)}>drop the pin</button>}
    </div>
  ),
}));
const place = {
  place: { place_id: "p1", formatted_address: "14 Test Drive", area: "Lekki Phase 1", city: "lagos", location: { lat: 6.4409, lng: 3.5362 }, precision: "rooftop" }, serviceable: true,
};
const quote = vi.fn(async (_req: QuoteRequest) => ({}));
vi.mock("@/lib/api", () => ({
  useApi: () => ({
    me: { addresses: async () => [] }, rewards: { vouchers: async () => [] }, plus: { get: async () => ({ member: true }) },
    orders: { quote: (req: QuoteRequest) => { void quote(req); return new Promise(() => {}); } },
    places: { suggestions: async () => ({ suggestions: [{ place_id: "p1", title: "14 Test Drive", subtitle: "Lekki" }] }), details: async () => place, reverse: vi.fn() },
  }),
}));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: { uid: "u1", isAnonymous: true }, isGuest: true, loading: false }) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }), usePathname: () => "/checkout" }));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a> }));

const { default: CheckoutPage } = await import("./page");
const { CartProvider, STORAGE_KEY } = await import("@/lib/cart");
const { LocationProvider } = await import("@/lib/location");
afterEach(() => { cleanup(); window.localStorage.clear(); });
const ready = { timeout: 8000 };

describe("the pin of a new address", () => {
  it("goes where the customer drops it, and back to the place when another one is chosen", async () => {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify({ items: [{
      key: "k", restaurant_id: "r1", restaurant_name: "Ofada Hub", item_id: "ofada", name: "Ofada rice", unit_price_kobo: 1, quantity: 1, selections: [], selection_labels: [],
    }] }));
    render(<QueryClientProvider client={new QueryClient()}><LocationProvider><CartProvider><CheckoutPage /></CartProvider></LocationProvider></QueryClientProvider>);
    fireEvent.click(await screen.findByRole("button", { name: /Add a delivery address/ }, ready));
    const sheet = within(screen.getByRole("dialog"));
    expect(sheet.queryByTestId("map-to-move")).toBeNull(); // no street yet: nothing to show
    fireEvent.change(sheet.getByLabelText("Street address"), { target: { value: "12 Test Street" } });
    const map = await sheet.findByTestId("map-to-move", undefined, ready);
    expect(map.textContent).toContain('{"lat":6.4478,"lng":3.4723}'); // the middle of the area
    expect(sheet.getByText("Drag the pin to where the rider should stop.")).toBeTruthy();

    drop = { lat: 6.4501, lng: 3.4711 };
    fireEvent.click(sheet.getByRole("button", { name: "drop the pin" }));
    await waitFor(() => expect(quote.mock.calls.at(-1)![0].delivery_address).toMatchObject({ line1: "12 Test Street", area: "Lekki Phase 1", location: drop }), ready);
    expect(screen.getByTestId("map").textContent).toContain("6.4501"); // the page's own map, which is only to look at

    fireEvent.change(sheet.getAllByRole("combobox")[0]!, { target: { value: "14 Test" } }); // the search
    fireEvent.mouseDown(await sheet.findByRole("option", { name: /14 Test Drive/ }, ready));
    await waitFor(() => expect(quote.mock.calls.at(-1)![0].delivery_address).toMatchObject({ line1: "14 Test Drive", location: place.place.location, place_id: "p1" }), ready);
  });
});
