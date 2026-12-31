import { ApiError, type PlaceLookup, type RestaurantLocation, type RestaurantLocationUpdate } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 });

const NOW: RestaurantLocation = {
  restaurant_id: "r-main", address: "1 Allen Avenue, Ikeja", area: "Ikeja", city: "lagos", location: { lat: 6.6018, lng: 3.3515 }, delivery_radius_km: 12,
  in_service_area: true, zone: "Lagos", maps_provider: "google",
};
const FOUND: PlaceLookup = {
  place: {
    place_id: "p-toyin", formatted_address: "30 Toyin Street, Ikeja", location: { lat: 6.6101, lng: 3.3499 }, area: "Ikeja", city: "lagos",
    precision: "street", source: "google",
  },
  serviceable: true, zone: "Lagos", city: "lagos",
};
const NEW = { address: "30 Toyin Street, Ikeja", location: { lat: 6.6101, lng: 3.3499 }, area: "Ikeja", place_id: "p-toyin" };
const api = {
  partner: {
    location: vi.fn(async (_rid: string) => NOW),
    updateLocation: vi.fn(async (_rid: string, { address, location }: RestaurantLocationUpdate): Promise<RestaurantLocation> => ({ ...NOW, address, location })),
  },
  places: {
    suggestions: vi.fn(async () => ({ suggestions: [{ place_id: "p-toyin", title: "30 Toyin Street", subtitle: "Ikeja", distance_m: null, source: "google" as const }], provider: "google" as const })),
    details: vi.fn(async () => FOUND),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));

const { LocationCard } = await import("./location-card");
function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><LocationCard rid="r-main" /></QueryClientProvider>);
  return qc;
}
async function pick() {
  fireEvent.change(await screen.findByRole("combobox", { name: "Move the pin to a new address" }), { target: { value: "30 Toyin" } });
  fireEvent.mouseDown(await screen.findByRole("option", { name: /30 Toyin Street/ }));
  await screen.findByLabelText("Address customers and riders see");
}
/** Big enough for a finger. */
const big = (name: string) => expect(screen.getByRole("button", { name }).className).toContain("min-h-11");

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

it("moves the shop once, however often it is pressed", async () => {
  show();
  await pick();
  const save = screen.getByRole("button", { name: "Save new location" });
  ["Save new location", "Cancel"].forEach(big);
  fireEvent.click(save);
  fireEvent.click(save); // before the page could switch it off
  await waitFor(() => expect(screen.queryByRole("button", { name: "Save new location" })).toBeNull());
  expect(screen.getByText("30 Toyin Street, Ikeja")).toBeTruthy();
  expect(api.partner.updateLocation.mock.calls).toEqual([["r-main", NEW]]);
});

it("offers the address's own place when the pin is far from it, and sends what was chosen once", async () => {
  show();
  await pick();
  const suggested = { lat: 6.62, lng: 3.36 };
  api.partner.updateLocation.mockRejectedValueOnce(new ApiError(422, "validation_failed",
    "The pin is 2.3 km from that address. Move the pin to your entrance, or confirm it.", { suggested_location: suggested, distance_km: 2.31 }));
  fireEvent.click(screen.getByRole("button", { name: "Save new location" }));
  expect((await screen.findByRole("alert")).textContent).toContain("This pin is 2.3 km from where that address is.");
  const match = screen.getByRole("button", { name: "Use the address match" });
  ["Use the address match", "Keep my pin"].forEach(big);
  fireEvent.click(match);
  fireEvent.click(match);
  await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
  expect(api.partner.updateLocation.mock.calls.slice(1)).toEqual([["r-main", { ...NEW, location: suggested }]]);
});

it("keeps a new pin that is not saved yet when the page can't be read again", async () => {
  const qc = show();
  await pick();
  api.partner.location.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
  await act(() => qc.invalidateQueries({ queryKey: ["location", "r-main"] }));
  await waitFor(() => expect(qc.getQueryState(["location", "r-main"])?.status).toBe("error"));
  await act(() => new Promise((r) => setTimeout(r, 30))); // the page hears of it a moment later
  expect((screen.getByLabelText("Address customers and riders see") as HTMLInputElement).value).toBe("30 Toyin Street, Ikeja");
});
