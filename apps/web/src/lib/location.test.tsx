import type { PlaceArea, SavedAddress } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const FESTAC: PlaceArea = { name: "Festac Town", city: "lagos", lat: 6.466, lng: 3.283 };
const SURULERE: PlaceArea = { name: "Surulere", city: "lagos", lat: 6.4969, lng: 3.3602 };
const ASATA: PlaceArea = { name: "Asata", city: "enugu", lat: 6.447, lng: 7.494 };
const areas = vi.fn(async (): Promise<PlaceArea[]> => [SURULERE, FESTAC, ASATA]);
const auth: { user: { uid: string } | null } = { user: { uid: "ada" } };
vi.mock("@/lib/api", () => ({ publicApi: { catalog: { areas } } }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ ...auth }) }));

const { addressToStartWith, isInArea, LocationProvider, useLocation } = await import("./location");
const { AreaOptions } = await import("@/components/area-options");

let here: ReturnType<typeof useLocation>;
const Probe = () => {
  here = useLocation();
  return <select aria-label="Area"><AreaOptions /></select>;
};
const page = (qc: QueryClient) => <QueryClientProvider client={qc}><LocationProvider><Probe /></LocationProvider></QueryClientProvider>;
function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = render(page(qc));
  return { ...view, again: () => view.rerender(page(qc)) };
}
const allThere = () => waitFor(() => expect(here.areas).toHaveLength(4)); // the server's three, and the one that is chosen
const address = (id: string, lat: number, lng: number) => ({ id, line1: "23 Road", location: { lat, lng } }) as SavedAddress;
const IN_FESTAC = address("a-festac", 6.4671, 3.2815);

afterEach(() => {
  cleanup();
  window.localStorage.clear();
  auth.user = { uid: "ada" };
  areas.mockClear();
});

describe("the delivery area", () => {
  it("can be every area of the server, by city and in the order of the alphabet", async () => {
    show();
    await allThere();
    expect(screen.getAllByRole("group").map((city) => [...city.children].map((o) => o.textContent))).toEqual([
      ["Festac Town", "Lekki Phase 1", "Surulere"], ["Asata"],
    ]);
  });

  it("is the one an address is in, not the nearest of a few, and stays for the next visit", async () => {
    const first = show();
    await allThere();
    act(() => expect(here.deliverTo(IN_FESTAC)).toBe(true));
    expect(here.area.name).toBe("Festac Town");
    expect(here.near).toEqual(IN_FESTAC.location); // what is near is near the door, not near the middle of the area
    first.unmount();
    areas.mockImplementationOnce(() => new Promise(() => undefined)); // the list is not there yet
    show();
    expect(here).toMatchObject({ area: { name: "Festac Town" }, usedId: "a-festac", near: IN_FESTAC.location });
    expect(here.areas.map((a) => a.name)).toContain("Festac Town"); // else the list would show another one as chosen
  });

  it("chosen by its name is wanted instead of the address", async () => {
    show();
    await allThere();
    act(() => { here.deliverTo(IN_FESTAC); });
    act(() => here.setArea("Surulere"));
    expect(here).toMatchObject({ area: { name: "Surulere" }, usedId: null, near: { lat: 6.4969, lng: 3.3602 } });
  });

  it("stays when an address is too far from every area we deliver to", async () => {
    show();
    await allThere();
    act(() => expect(here.deliverTo(address("abuja", 9.0765, 7.3986))).toBe(false));
    expect(here).toMatchObject({ area: { name: "Lekki Phase 1" }, usedId: null });
  });

  it("is not known as long as nobody has said where they are", async () => {
    const first = show();
    await allThere();
    expect(here).toMatchObject({ area: { name: "Lekki Phase 1" }, known: false }); // only where the site starts
    act(() => { here.deliverTo(address("abuja", 9.0765, 7.3986)); });
    expect(here.known).toBe(false);
    act(() => here.setArea("Surulere"));
    expect(here.known).toBe(true);
    first.unmount();
    show();
    expect(here.known).toBe(true);
  });

  it("that was chosen before the site knew them all still counts", () => {
    window.localStorage.setItem("gudmeal.area.v1", "Independence Layout");
    show();
    expect(here.area).toMatchObject({ name: "Independence Layout", city: "enugu" });
  });
});

describe("an address in use", () => {
  it("belongs to who used it: somebody else in this browser sees the middle of the area", async () => {
    const view = show();
    await allThere();
    act(() => { here.deliverTo(IN_FESTAC); });
    auth.user = { uid: "bayo" };
    view.again();
    expect(here).toMatchObject({ area: { name: "Festac Town" }, usedId: null, near: { lat: 6.466, lng: 3.283 } });
  });

  it("after a sign-in is their first one, unless they used one here before", async () => {
    auth.user = { uid: "guest" };
    const view = show();
    await allThere();
    const { startNear } = here; // of the page on which they sign in
    auth.user = { uid: "ada" };
    view.again();
    act(() => startNear([IN_FESTAC, address("a-2", 6.4969, 3.3602)]));
    expect(here).toMatchObject({ area: { name: "Festac Town" }, usedId: "a-festac" });
    act(() => { here.deliverTo(address("a-2", 6.4969, 3.3602)); });
    act(() => startNear([IN_FESTAC]));
    expect(here.usedId).toBe("a-2");
  });

  it("is what an order starts with; else one in the chosen area, else the first", async () => {
    show();
    await allThere();
    const [home, work] = [IN_FESTAC, address("a-work", 6.4971, 3.361)];
    act(() => here.setArea("Surulere"));
    expect(addressToStartWith([home, work], here)).toBe(work);
    act(() => here.setArea("Asata"));
    expect(addressToStartWith([home, work], here)).toBe(home);
    expect(isInArea(home, here)).toBe(false); // the page says so
    act(() => { here.deliverTo(work); });
    expect(addressToStartWith([home, work], here)).toBe(work);
    expect(isInArea(work, here)).toBe(true);
    expect(addressToStartWith([], here)).toBeUndefined();
  });
});
