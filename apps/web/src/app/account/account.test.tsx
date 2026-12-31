import { ApiError, type IfUnavailable, type NoticeChoices, type PlaceLookup, type SavedAddress } from "@gudmeal/api-client";
import { onlineManager, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 });

const home = { id: "a1", label: "Home", line1: "5 Admiralty Way", area: "Lekki Phase 1", location: { lat: 6.4478, lng: 3.4723 }, contact_phone: null as string | null };
/** An address as checkout has saved it, with everything the server knows of one. */
const work = {
  id: "a2", label: "Saved at checkout", line1: "12 Test Street", area: "Yaba", city: "Lagos", state: "Lagos", location: { lat: 6.5095, lng: 3.3711 },
  estate: "Test Estate", building: "Block C, flat 4", gate: "Gate 2", instructions: "Blue gate", contact_phone: "+2348035550000", place_id: "p-old",
};
let saved: ({ id: string } & Partial<SavedAddress>)[] = [home];
let profile: { allergens: string[]; dietary: string[]; personalisation_consent: boolean; if_unavailable?: IfUnavailable; notices?: NoticeChoices };
const drive: PlaceLookup = {
  place: {
    place_id: "p-new", formatted_address: "14 Test Drive, Ikoyi, Lagos", area: "Ikoyi", city: "lagos", location: { lat: 6.4549, lng: 3.4246 },
    precision: "rooftop", source: "google",
  },
  serviceable: true, zone: "island", city: "lagos",
};
const api = {
  me: {
    profile: vi.fn(async () => profile), addresses: vi.fn(async () => saved),
    updateProfile: vi.fn(async (change: object) => (profile = { ...profile, ...change })),
    updateAddress: vi.fn(async (id: string, a: object) => {
      const next = { id, ...a };
      saved = saved.map((one) => (one.id === id ? next : one));
      return next;
    }),
    deleteAddress: vi.fn(async (id: string) => { saved = saved.filter((one) => one.id !== id); }),
    addAddress: vi.fn(async (a: object) => {
      const next = { id: "a9", ...a };
      saved = [...saved, next];
      return next;
    }),
  },
  rewards: { vouchers: vi.fn(async () => [] as object[]) },
  places: {
    suggestions: vi.fn(async () => ({ suggestions: [{ place_id: "p-new", title: "14 Test Drive", subtitle: "Ikoyi" }] })),
    details: vi.fn(async () => drive), reverse: vi.fn(async () => drive),
  },
};
const catalog = { restaurants: vi.fn(async (_q: object) => [] as object[]), areas: async () => [], publicConfig: async () => ({}) };
const user = { uid: "u1", isAnonymous: false, displayName: "Ada" as string | null, providerData: [] };
const rename = vi.fn(async (name: string) => { user.displayName = name; });
vi.mock("@/lib/api", () => ({ useApi: () => api, useAgentsApi: () => ({}), publicApi: { catalog } }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user, isGuest: false, loading: false, signOut: vi.fn(), rename }) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }), usePathname: () => "/account", useSearchParams: () => new URLSearchParams() }));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: ReactNode }) => <a href={href}>{children}</a> }));
vi.mock("@/components/whatsapp-connect", () => ({ WhatsAppConnect: () => null }));

const { default: AccountPage } = await import("./page");
const { LocationProvider } = await import("@/lib/location");
const areaKept = () => (JSON.parse(window.localStorage.getItem("gudmeal.area.v2") ?? "null") as { name: string } | null)?.name;

function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(<QueryClientProvider client={qc}><LocationProvider><AccountPage /></LocationProvider></QueryClientProvider>);
  return qc;
}
const fill = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const text = (label: string) => (screen.getByLabelText(label) as HTMLInputElement).value;
const offline = new ApiError(0, "network_error", "We couldn't reach Yummy Chops. Check your connection and try again.");
/** For the first page of all, and for what comes only after two answers, on a computer with a lot to do. */
const patient = { timeout: 8000 };

beforeEach(() => {
  saved = [home];
  profile = { allergens: ["peanuts"], dietary: ["halal"], personalisation_consent: false };
  user.displayName = "Ada";
  vi.clearAllMocks();
});
afterEach(() => {
  cleanup();
  window.localStorage.clear();
  onlineManager.setOnline(true);
  Reflect.deleteProperty(navigator, "geolocation");
});

describe("profile page (audit of 24 December 2026)", () => {
  it("does not offer to save food preferences it could not read: that would wipe the allergies", async () => {
    api.me.profile.mockRejectedValueOnce(new Error("We couldn't reach Yummy Chops"));
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Try again" }, patient));
    await waitFor(() => expect((screen.getByLabelText("Allergies") as HTMLInputElement).value).toBe("peanuts"));
    fireEvent.click(screen.getByRole("button", { name: /Save preferences/ }));
    await waitFor(() => expect(api.me.updateProfile).toHaveBeenCalledWith({ allergens: ["peanuts"], dietary: ["halal"], personalisation_consent: false }));
  });

  it("asks for the rider's number when the Home address has none, and keeps it there", async () => {
    show();
    fireEvent.change(await screen.findByLabelText("Phone number for the rider"), { target: { value: "0803 123 4567" } });
    fireEvent.click(screen.getByRole("button", { name: "Save number" }));
    await waitFor(() => expect(api.me.updateAddress).toHaveBeenCalled());
    const { id: _, ...rest } = home; // nothing else of the address is lost: the whole of it is replaced
    expect(api.me.updateAddress).toHaveBeenCalledWith("a1", { ...rest, contact_phone: "+2348031234567" });
  });

  it("says how to pay, and has no wallet", async () => {
    show();
    fireEvent.click(await screen.findByRole("button", { name: /Payment methods/ }));
    const sheet = screen.getByRole("dialog", { name: "Payments" });
    expect(sheet.textContent).toMatch(/Card, bank transfer or USSD.*secure payment page\. Yummy Chops never stores your card\..*go back the way you paid/);
    expect(document.body.textContent).not.toMatch(/wallet|pay on delivery|cash/i);
  });

  it("deals: their own vouchers first, then the offers of the shops near them, each with the code to type", async () => {
    api.rewards.vouchers.mockResolvedValueOnce([
      { code: "YCP-M4NZM5", description: "500 Yummy points", value_kobo: 50_000, min_subtotal_kobo: 200_000, ends_at: null, source: "points" },
    ]);
    catalog.restaurants.mockResolvedValueOnce([
      { id: "r1", name: "Jollof Junction", promotions: [{ code: "JOLLOF20", label: "20% off (up to ₦2,000)" }] },
      { id: "r2", name: "Kiln & Crust", promotions: [{ code: "PIZZA1500", label: "₦1,500 off pizzas over ₦9,000" }, { code: "KILN", label: "KILN" }] },
    ]);
    show();
    fireEvent.click(await screen.findByRole("button", { name: /Promo codes and deals/ }));
    const list = async (name: string) => within(await screen.findByRole("list", { name })).getAllByRole("listitem").map((l) => l.textContent);
    expect(await list("Your vouchers")).toEqual(["₦500 off500 Yummy points · orders from ₦2,000Code: YCP-M4NZM5 Copy code"]);
    const deals = await list("Deals near you");
    expect(deals).toHaveLength(3);
    expect(deals[0]).toContain("Jollof Junction20% off (up to ₦2,000). Type JOLLOF20 at checkout.");
    expect(screen.getByRole("link", { name: "Jollof Junction" }).getAttribute("href")).toBe("/restaurants/r1");
    expect(catalog.restaurants).toHaveBeenCalledWith(expect.objectContaining({ city: "lagos", vertical: "all", category: "promotions" }));
  });

  it("says when there are no deals, and when they could not be read", async () => {
    catalog.restaurants.mockRejectedValueOnce(offline);
    show();
    fireEvent.click(await screen.findByRole("button", { name: /Promo codes and deals/ }));
    expect((await screen.findByRole("alert")).textContent).toContain(offline.message);
    fireEvent.click(within(screen.getByRole("alert")).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("No deals in your area right now.")).toBeTruthy();
    expect(screen.queryByText("Your vouchers")).toBeNull();
  });

  it("the name can be changed: in the profile, then in the account, and again when only the account did not take it", async () => {
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Change your name" }));
    expect(text("Your name")).toBe("Ada");
    fill("Your name", "  ");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByRole("alert").textContent).toBe("Enter your name");
    expect(api.me.updateProfile).not.toHaveBeenCalled();

    rename.mockRejectedValueOnce(new Error("Firebase: Error (auth/network-request-failed)."));
    fill("Your name", " Ada  Obi ");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Shops and riders can't read your new name yet. Press “Save” again.");
    expect(screen.getByRole("heading", { name: "Ada" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect((await screen.findByRole("status")).textContent).toBe("Your name is saved.");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("heading", { name: "Ada Obi" })).toBeTruthy();
    expect(api.me.updateProfile.mock.calls).toEqual([[{ display_name: "Ada Obi" }], [{ display_name: "Ada Obi" }]]);
    expect(rename.mock.calls).toEqual([["Ada Obi"], ["Ada Obi"]]);
  });

  it("a link to the notices lands on them once they are there", async () => {
    const toView = vi.fn();
    Element.prototype.scrollIntoView = toView;
    window.history.replaceState(null, "", "/account#notices");
    profile.notices = { rewards: true, email: true, sms: true, whatsapp: true };
    show();
    await screen.findByRole("heading", { name: "Notices" });
    await waitFor(() => expect(toView.mock.contexts.map((e) => (e as Element).id)).toEqual(["notices"]));
    window.history.replaceState(null, "", "/");
    Reflect.deleteProperty(Element.prototype, "scrollIntoView");
  });

  it("where only the neighbourhood is known, Home needs a street and a number before it is saved", async () => {
    saved = [];
    const near = { ...drive, place: { ...drive.place, formatted_address: "Near Oniru, Lagos", area: "Oniru", precision: "area" as const } };
    api.places.reverse.mockResolvedValueOnce(near);
    const getCurrentPosition = (ok: PositionCallback) => ok({ coords: { latitude: 6.4366, longitude: 3.4517 } } as GeolocationPosition);
    Object.defineProperty(navigator, "geolocation", { value: { getCurrentPosition }, configurable: true });
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Use my location" }));
    expect(((await screen.findByLabelText("Street and house number")) as HTMLInputElement).value).toBe("");
    expect(screen.getByText(/not the street: Near Oniru, Lagos/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Save as Home" }));
    expect(screen.getByRole("alert").textContent).toBe("Add your street and house number so the rider can find you");
    expect(api.me.addAddress).not.toHaveBeenCalled();
    fill("Street and house number", "3 Test Close ");
    fireEvent.click(screen.getByRole("button", { name: "Save as Home" }));
    await waitFor(() => expect(api.me.addAddress).toHaveBeenCalledWith(expect.objectContaining({
      label: "Home", line1: "3 Test Close", area: "Oniru", city: "Lagos", location: { lat: 6.4366, lng: 3.4517 },
    })));
    expect(await screen.findByRole("button", { name: "Change" })).toBeTruthy(); // it is Home now
  });

  it("does not ask when it has one", async () => {
    saved = [{ ...home, contact_phone: "+2348035550000" }];
    show();
    expect((await screen.findAllByText(/5 Admiralty Way/)).length).toBeGreaterThan(0);
    expect(screen.queryByLabelText("Phone number for the rider")).toBeNull();
  });
});

describe("saved addresses", () => {
  const card = () => document.querySelector<HTMLElement>("#addresses")!;
  const sheet = () => within(screen.getByRole("dialog"));

  it("are shown in full, and one can get a name and everything that leads to the door", async () => {
    saved = [home, work];
    show();
    expect(await within(card()).findByText("Block C, flat 4, 12 Test Street, Test Estate, Yaba")).toBeTruthy();
    expect(within(card()).getByText("Gate: Gate 2")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Change Saved at checkout" }));
    expect(screen.getByRole("dialog", { name: "Change this address" })).toBeTruthy();
    expect([text("Name (optional)"), text("Street address"), text("Estate (optional)"), text("House, block, floor or flat (optional)"),
      text("Gate or entrance (optional)"), text("Instructions for the rider (optional)")])
      .toEqual(["Saved at checkout", "12 Test Street", "Test Estate", "Block C, flat 4", "Gate 2", "Blue gate"]);
    fill("Name (optional)", " Office ");
    fill("House, block, floor or flat (optional)", "Third floor");
    fill("Gate or entrance (optional)", "");
    const save = sheet().getByRole("button", { name: "Save address" });
    act(() => { save.click(); save.click(); }); // before anything is drawn in between
    expect(await within(card()).findByText("Third floor, 12 Test Street, Test Estate, Yaba")).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
    const { id: _, ...rest } = work;
    expect(api.me.updateAddress.mock.calls).toEqual([["a2", { ...rest, label: "Office", building: "Third floor", gate: null }]]);
    expect(screen.getByRole("button", { name: "Change Office" })).toBeTruthy();
    expect(areaKept()).toBeUndefined(); // the shops on the home page stay those they chose
  });

  it("one can move to another place: the street, the area and the pin come from there", async () => {
    saved = [home, work];
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Change Saved at checkout" }));
    fireEvent.change(screen.getByRole("combobox", { name: /another place/ }), { target: { value: "14 Test" } });
    fireEvent.mouseDown(await screen.findByRole("option", { name: /14 Test Drive/ }, patient));
    expect(await screen.findByText(/Yummy Chops delivers here: 14 Test Drive/, undefined, patient)).toBeTruthy();
    expect(screen.getByText("Are the house, the gate and the instructions below still right?")).toBeTruthy();
    expect(text("Street address")).toBe("14 Test Drive, Ikoyi, Lagos");
    fireEvent.click(sheet().getByRole("button", { name: "Save address" }));
    await waitFor(() => expect(api.me.updateAddress).toHaveBeenCalledWith("a2", expect.objectContaining({
      line1: "14 Test Drive, Ikoyi, Lagos", area: "Ikoyi", city: "Lagos", state: "Lagos", location: { lat: 6.4549, lng: 3.4246 }, place_id: "p-new",
      contact_phone: "+2348035550000",
    })));
  });

  it("a place without a street needs one to be typed, and one we don't deliver to can't be saved", async () => {
    saved = [work];
    api.places.details.mockResolvedValueOnce({ ...drive, place: { ...drive.place, formatted_address: "Ikoyi, Lagos", precision: "area" } })
      .mockResolvedValueOnce({ ...drive, serviceable: false });
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Change Saved at checkout" }));
    const pick = async () => {
      fireEvent.change(screen.getByRole("combobox", { name: /another place/ }), { target: { value: `Ikoyi ${api.places.details.mock.calls.length}` } });
      fireEvent.mouseDown(await screen.findByRole("option", { name: /14 Test Drive/ }, patient));
    };
    const save = () => sheet().getByRole<HTMLButtonElement>("button", { name: "Save address" });
    await pick();
    expect((await screen.findByRole("alert", undefined, patient)).textContent).toBe("Add your street and house number so the rider can find you");
    expect(text("Street address")).toBe(""); // the old street is not there
    expect(save().disabled).toBe(true);
    fill("Street address", "3 Test Close");
    expect(save().disabled).toBe(false);
    await pick();
    expect(await screen.findByText("This address is outside our delivery area for now.", undefined, patient)).toBeTruthy();
    expect(save().disabled).toBe(true);
  });

  it("a wrong phone number is said at once, and what the server refuses stays in the sheet", async () => {
    saved = [work];
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Change Saved at checkout" }));
    fill("Phone number for the rider", "0803 12");
    expect(screen.getByRole("alert").textContent).toMatch(/Enter a Nigerian phone number/);
    expect(sheet().getByRole<HTMLButtonElement>("button", { name: "Save address" }).disabled).toBe(true);
    fill("Phone number for the rider", "0803 123 4567");
    api.me.updateAddress.mockRejectedValueOnce(offline);
    fireEvent.click(sheet().getByRole("button", { name: "Save address" }));
    expect((await screen.findByRole("alert")).textContent).toBe(offline.message);
    expect(text("Phone number for the rider")).toBe("0803 123 4567"); // nothing typed is lost
    fireEvent.click(sheet().getByRole("button", { name: "Save address" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.me.updateAddress).toHaveBeenLastCalledWith("a2", expect.objectContaining({ contact_phone: "+2348031234567" }));
  });

  it("one is removed after asking, once, and the sheet says why when it could not be", async () => {
    saved = [home, work];
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Remove Saved at checkout" }));
    expect(screen.getByRole("dialog", { name: "Remove this address?" }).textContent).toContain("12 Test Street");
    expect(api.me.deleteAddress).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Keep it" }));
    expect(screen.queryByRole("dialog")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Remove Saved at checkout" }));
    api.me.deleteAddress.mockRejectedValueOnce(offline);
    fireEvent.click(screen.getByRole("button", { name: "Yes, remove it" }));
    expect((await screen.findByRole("alert")).textContent).toBe(offline.message);
    act(() => { screen.getByRole("button", { name: "Yes, remove it" }).click(); screen.getByRole("button", { name: "Yes, remove it" }).click(); });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.me.deleteAddress.mock.calls).toEqual([["a2"], ["a2"]]); // refused, then removed
    expect(within(card()).queryByText(/12 Test Street/)).toBeNull();
    expect(within(card()).getByText("5 Admiralty Way, Lekki Phase 1")).toBeTruthy();
  });

  it("say when there are none, and when they could not be read, also when the browser says that it is offline", async () => {
    onlineManager.setOnline(false);
    api.me.addresses.mockRejectedValueOnce(offline);
    show();
    expect(await within(card()).findByText(offline.message)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Use my location" })).toBeNull(); // Home may be there: no second one
    saved = [];
    fireEvent.click(within(card()).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Addresses you use at checkout are saved here.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Use my location" })).toBeTruthy();
  });

  it("Home moves with its shops: the area of the home page is the new one", async () => {
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Change" }));
    fireEvent.change(screen.getByRole("combobox", { name: /another place/ }), { target: { value: "14 Test" } });
    fireEvent.mouseDown(await screen.findByRole("option", { name: /14 Test Drive/ }, patient));
    await screen.findByText(/Yummy Chops delivers here/, undefined, patient);
    expect(screen.queryByText(/still right/)).toBeNull(); // there was no house or gate to look at again
    fireEvent.click(sheet().getByRole("button", { name: "Save address" }));
    await waitFor(() => expect(areaKept()).toBe("Ikoyi"));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("also when it is saved in the moment in which the place is found", async () => {
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Change" }, patient));
    const save = sheet().getByRole("button", { name: "Save address" });
    const early = new MutationObserver(() => {
      if (!screen.queryByText(/Yummy Chops delivers here/)) return;
      early.disconnect();
      save.click(); // the page is drawn, and nothing that comes after drawing has run yet
    });
    early.observe(document.body, { childList: true, subtree: true });
    fireEvent.change(screen.getByRole("combobox", { name: /another place/ }), { target: { value: "14 Test" } });
    fireEvent.mouseDown(await screen.findByRole("option", { name: /14 Test Drive/ }, patient));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull(), patient);
    expect(api.me.updateAddress.mock.calls[0]![1]).toMatchObject({ line1: "14 Test Drive, Ikoyi, Lagos", area: "Ikoyi" });
    expect(areaKept()).toBe("Ikoyi");
  });
});

describe("if something is sold out", () => {
  const radio = (name: string) => screen.getByRole<HTMLInputElement>("radio", { name });

  it("is saved as soon as it is chosen, leaves what is typed above alone, and lets old prices go", async () => {
    profile.if_unavailable = "ask";
    const qc = show();
    expect((await screen.findByRole<HTMLInputElement>("radio", { name: "Ask me" })).checked).toBe(true);
    expect(screen.getByRole("heading", { name: "If something is sold out" })).toBeTruthy();
    fill("Allergies", "peanuts, eggs");
    qc.setQueryData(["quote", "r1"], { if_unavailable: "ask" });
    fireEvent.click(radio("Take it off and refund me"));
    expect(await screen.findByText("Saved")).toBeTruthy();
    expect(api.me.updateProfile.mock.calls).toEqual([[{ if_unavailable: "remove" }]]);
    expect(radio("Take it off and refund me").checked).toBe(true);
    expect(text("Allergies")).toBe("peanuts, eggs"); // not saved yet, and not lost
    expect(qc.getQueryData(["quote", "r1"])).toBeUndefined();
  });

  it("the last of two quick choices is the one that stays", async () => {
    profile.if_unavailable = "ask";
    show();
    await screen.findByRole("radio", { name: "Ask me" });
    fireEvent.click(radio("Take it off and refund me"));
    fireEvent.click(radio("Cancel the whole order"));
    await waitFor(() => expect(api.me.updateProfile.mock.calls).toEqual([[{ if_unavailable: "remove" }], [{ if_unavailable: "cancel" }]]));
    expect(await screen.findByText("Saved")).toBeTruthy();
    expect(radio("Cancel the whole order").checked).toBe(true);
  });

  it("goes back to what is saved when the server refuses, and says why", async () => {
    profile.if_unavailable = "remove";
    show();
    await screen.findByRole("radio", { name: "Ask me" });
    api.me.updateProfile.mockRejectedValueOnce(offline);
    fireEvent.click(radio("Cancel the whole order"));
    expect((await screen.findByRole("alert")).textContent).toBe(offline.message);
    expect(radio("Take it off and refund me").checked).toBe(true);
  });

  it("is not there when the server does not know it", async () => {
    show();
    await waitFor(() => expect(text("Allergies")).toBe("peanuts"));
    expect(screen.queryByText("If something is sold out")).toBeNull();
  });
});
