import type { PlaceLookup, PlaceSuggestion } from "@gudmeal/api-client";
import { AddressSearch, MapView, projectPoints } from "@gudmeal/ui";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

afterEach(cleanup);

const suggestion: PlaceSuggestion = {
  place_id: "ChIJ-admiralty", title: "5 Admiralty Way", subtitle: "Lekki Phase 1, Lagos", distance_m: 900, source: "google",
};
const lookup: PlaceLookup = {
  place: {
    place_id: "ChIJ-admiralty", formatted_address: "5 Admiralty Way, Lekki Phase 1, Lagos", location: { lat: 6.4478, lng: 3.4723 },
    area: "Lekki Phase 1", city: "lagos", precision: "rooftop", source: "google",
  },
  serviceable: true, zone: "island", city: "lagos",
};

describe("AddressSearch", () => {
  it("searches through the API with one session per pick and returns the chosen place", async () => {
    const search = vi.fn(async (_q: string, _session: string) => [suggestion]);
    const details = vi.fn(async (_placeId: string, _session: string) => lookup);
    const onPicked = vi.fn();
    function Parent() {
      const [, setN] = useState(0);
      return <AddressSearch search={(q, s) => search(q, s)} details={(id, s) => details(id, s)} onPicked={(l) => { onPicked(l); setN((n) => n + 1); }} />;
    }
    render(<Parent />);

    fireEvent.change(screen.getByRole("combobox", { name: "Find your address" }), { target: { value: "Ad" } });
    await new Promise((r) => setTimeout(r, 450));
    expect(search).not.toHaveBeenCalled(); // under 3 characters: no request

    fireEvent.change(screen.getByRole("combobox"), { target: { value: "Admiralty" } });
    const option = await screen.findByRole("option", { name: /5 Admiralty Way/ });
    expect(option.textContent).toContain("900 m");
    fireEvent.mouseDown(option);

    await waitFor(() => expect(onPicked).toHaveBeenCalledWith(lookup));
    // The list stays closed after a pick, even when the parent re-renders with new inline callbacks.
    await new Promise((r) => setTimeout(r, 450));
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(search).toHaveBeenCalledTimes(1);
    const searchSession = search.mock.calls[0]![1];
    const pickSession = details.mock.calls[0]![1];
    expect(searchSession).toMatch(/^[0-9a-f]{32}$/);
    expect(pickSession).toBe(searchSession);
  });

  it("explains when the browser cannot share a location", async () => {
    const original = Object.getOwnPropertyDescriptor(window.navigator, "geolocation");
    Object.defineProperty(window.navigator, "geolocation", {
      configurable: true,
      value: { getCurrentPosition: (_ok: unknown, fail: () => void) => fail() },
    });
    render(<AddressSearch search={vi.fn(async () => [])} details={vi.fn()} reverse={vi.fn()} onPicked={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Use my current location" }));
    expect(await screen.findByRole("alert")).toHaveProperty("textContent", "Location is off or blocked. Search for your address instead.");
    if (original) Object.defineProperty(window.navigator, "geolocation", original);
  });
});

describe("MapView with Google's tiles", () => {
  it("builds the map once, however often the page around it is drawn again", async () => {
    // It was rebuilt on every redraw: each one is billed, and the customer's zoom and position were lost.
    const built = vi.fn();
    class FakeMap { constructor() { built(); } fitBounds() {} setCenter() {} setZoom() {} }
    class Bounds { extend() {} }
    class Pin { setMap() {} addListener() {} getPosition() { return null; } }
    vi.stubGlobal("google", { maps: { Map: FakeMap, LatLngBounds: Bounds, Marker: Pin, Polyline: Pin } });
    try {
      const pins = [{ point: { lat: 6.4478, lng: 3.4723 }, kind: "home" as const, label: "Home" }];
      const view = render(<MapView googleKey="test-key" pins={pins} />);
      await waitFor(() => expect(built).toHaveBeenCalledTimes(1));
      for (let i = 0; i < 3; i++) view.rerender(<MapView googleKey="test-key" pins={[...pins]} />);
      await new Promise((r) => setTimeout(r, 30));
      expect(built).toHaveBeenCalledTimes(1);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("a tap on a shop's pin does what the page wants now, not what it wanted when the map was built", async () => {
    const taps: (() => void)[] = [];
    class FakeMap { fitBounds() {} setCenter() {} setZoom() {} }
    class Bounds { extend() {} }
    class Pin { setMap() {} addListener(_: string, on: () => void) { taps.push(on); } getPosition() { return null; } }
    vi.stubGlobal("google", { maps: { Map: FakeMap, LatLngBounds: Bounds, Marker: Pin, Polyline: Pin } });
    try {
      const pins = [{ point: { lat: 6.4478, lng: 3.4723 }, kind: "place" as const, label: "Suya Lane", id: "s1" }];
      const [first, now] = [vi.fn(), vi.fn()];
      const view = render(<MapView googleKey="test-key" pins={pins} onPinClick={first} />);
      await waitFor(() => expect(taps).toHaveLength(1));
      expect(screen.getByRole("group", { name: "Map showing Suya Lane" })).toBeTruthy(); // not a picture: it can be used
      view.rerender(<MapView googleKey="test-key" pins={[...pins]} onPinClick={now} />);
      taps[0]!();
      expect(first).not.toHaveBeenCalled();
      expect(now).toHaveBeenCalledWith("s1");
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

describe("MapView", () => {
  it("draws a schematic map with pins, the route and an accessible description when there is no key", () => {
    const onPinClick = vi.fn();
    render(
      <MapView
        route="_p~iF~ps|U_ulLnnqC"
        onPinClick={onPinClick}
        pins={[
          { point: { lat: 6.431, lng: 3.421 }, kind: "kitchen", label: "Suya Lane", id: "k" },
          { point: { lat: 6.4478, lng: 3.4723 }, kind: "home", label: "You" },
          { point: { lat: 6.44, lng: 3.45 }, kind: "rider", label: "Musa" },
        ]}
      />,
    );
    // A group and not a picture: the pins in it can be pressed.
    const map = screen.getByRole("group", { name: "Map showing Suya Lane, You, Musa" });
    expect(map.querySelector("polyline")).not.toBeNull();
    expect(screen.getByText("Map preview · not to scale")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Suya Lane" }));
    expect(onPinClick).toHaveBeenCalledWith("k");
    fireEvent.keyDown(screen.getByRole("button", { name: "Suya Lane" }), { key: "Enter" });
    expect(onPinClick).toHaveBeenCalledTimes(2);
    // Beside the pin counts, too: a finger needs 44 px. Only the pin that can be pressed has such a circle.
    const around = map.querySelectorAll('circle[stroke-width="44"]');
    expect(around).toHaveLength(1);
    fireEvent.click(around[0]!);
    expect(onPinClick).toHaveBeenCalledTimes(3);
  });

  it("names a few places, and only counts many", () => {
    const pins = Array.from({ length: 9 }, (_, i) => ({ point: { lat: 6.4 + i / 100, lng: 3.4 }, kind: "place" as const, label: `Shop ${i}`, id: `s${i}` }));
    render(<MapView pins={pins} onPinClick={() => undefined} />);
    expect(screen.getByRole("group", { name: "Map showing 9 places" })).toBeTruthy();
    expect(screen.getAllByRole("button")).toHaveLength(9);
    cleanup();
    render(<MapView pins={pins.slice(0, 2)} />);
    expect(screen.getByRole("img", { name: "Map showing Shop 0, Shop 1" })).toBeTruthy(); // nothing to press: a picture
  });

  it("keeps north up and every pin inside the box", () => {
    const lekki = { lat: 6.4478, lng: 3.4723 }, yaba = { lat: 6.5095, lng: 3.3711 };
    const project = projectPoints([lekki, yaba], { width: 300, height: 200 });
    const a = project(lekki), y = project(yaba);
    expect(y.y).toBeLessThan(a.y);
    expect(y.x).toBeLessThan(a.x);
    for (const p of [a, y]) {
      expect(p.x).toBeGreaterThanOrEqual(0);
      expect(p.x).toBeLessThanOrEqual(300);
      expect(p.y).toBeGreaterThanOrEqual(0);
      expect(p.y).toBeLessThanOrEqual(200);
    }
  });
});
