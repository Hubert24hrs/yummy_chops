import type { PlaceLookup } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// Guest mode on the website (ADR-0032): nobody is asked to sign in outside the account page. (The page of a guest's order:
// app/orders/[id]/order.test.tsx.)
const guest: {
  uid: string; isAnonymous: boolean; displayName: string | null; email: string | null; phoneNumber: string | null; providerData: { providerId: string }[];
} = { uid: "guest-1", isAnonymous: true, displayName: null, email: null, phoneNumber: null, providerData: [] };
const auth = {
  user: guest as typeof guest | null, loading: false, isGuest: true, guestError: null as unknown,
  retryGuest: vi.fn(async () => undefined), signOut: vi.fn(async () => undefined),
  signInWithGoogle: vi.fn(async () => "linked"), signInWithApple: vi.fn(async () => "linked"),
  askWhereToDeliver: false, askedWhereToDeliver: vi.fn(), sessionEnded: false, continueAsGuest: vi.fn(),
  leftGuest: false, closeLeftGuest: vi.fn(),
};
const push = vi.fn();
let apple = false;
vi.mock("@/lib/auth", () => ({
  useAuth: () => auth,
  authErrorMessage: (e: Error) => e.message,
  get APPLE_SIGN_IN() { return apple; },
}));

const lookup: PlaceLookup = {
  place: {
    place_id: "ChIJ-admiralty", formatted_address: "5 Admiralty Way, Lekki Phase 1, Lagos", location: { lat: 6.4478, lng: 3.4723 },
    area: "Lekki Phase 1", city: "lagos", precision: "rooftop", source: "google",
  },
  serviceable: true, zone: "island", city: "lagos",
};
let saved: object[] = [];
const api = {
  me: {
    profile: vi.fn(async () => ({ allergens: [], dietary: [], personalisation_consent: true })),
    addresses: vi.fn(async () => saved),
    addAddress: vi.fn(async (a: object) => { const s = { id: "home-1", ...a }; saved = [s]; return s; }),
    updateAddress: vi.fn(async (id: string, a: object) => { const s = { id, ...a }; saved = [s]; return s; }),
    updateProfile: vi.fn(),
  },
  places: { reverse: vi.fn(async () => lookup) },
  whatsapp: { status: vi.fn(async () => ({ enabled: false, linked: false })) },
  orders: { list: vi.fn(async () => []), summary: vi.fn(async () => ({ completed_count: 0 })) },
};
vi.mock("@/lib/api", () => ({ useApi: () => api, useAgentsApi: () => ({ deleteAllThreads: vi.fn(async () => undefined) }) }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: vi.fn() }),
  usePathname: () => "/account",
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("next/link", () => ({
  default: ({ href, children, className }: { href: string; children: React.ReactNode; className?: string }) =>
    <a href={href} className={className}>{children}</a>,
}));

const { RequireAuth } = await import("./require-auth");
const { SwitchedNote } = await import("./switched-note");
const { Header } = await import("./header");
const { default: AccountPage } = await import("@/app/account/page");
const { default: OrdersPage } = await import("@/app/orders/page");
const { CartProvider } = await import("@/lib/cart");
const { LocationProvider } = await import("@/lib/location");

function show(page: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={qc}><LocationProvider><CartProvider>{page}</CartProvider></LocationProvider></QueryClientProvider>);
}

beforeEach(() => {
  auth.user = guest;
  auth.isGuest = true;
  auth.guestError = null;
  auth.sessionEnded = false;
  auth.leftGuest = false;
  apple = false;
  saved = [];
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  Reflect.deleteProperty(navigator, "geolocation");
});

describe("no sign-in walls", () => {
  it("a guest gets the page straight away", () => {
    show(<RequireAuth><p>orders here</p></RequireAuth>);
    expect(screen.getByText("orders here")).toBeTruthy();
    expect(screen.queryByText(/Sign in/i)).toBeNull();
  });

  it("while the guest signs in it shows a skeleton, never a sign-in prompt", () => {
    auth.user = null;
    const view = show(<RequireAuth><p>orders here</p></RequireAuth>);
    expect(screen.queryByText("orders here")).toBeNull();
    expect(view.container.querySelector("[aria-busy='true']")).toBeTruthy();
    expect(screen.queryByText(/Sign in/i)).toBeNull();
  });

  it("when the guest sign-in fails it offers Try again", () => {
    auth.user = null;
    auth.guestError = new Error("offline");
    show(<RequireAuth><p>orders here</p></RequireAuth>);
    expect(screen.getByRole("heading", { name: "We can't connect right now" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(auth.retryGuest).toHaveBeenCalled();
  });

  it("somebody whose sign-in has ended is told so, and can sign in again or go on as a guest", () => {
    auth.user = null;
    auth.isGuest = false;
    auth.sessionEnded = true;
    window.history.replaceState(null, "", "/orders?tab=scheduled");
    show(<RequireAuth><p>orders here</p></RequireAuth>);
    expect(screen.getByRole("heading", { name: "Sign in again to see your orders" })).toBeTruthy();
    expect(screen.queryByText("orders here")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(push).toHaveBeenCalledWith("/login?next=%2Forders%3Ftab%3Dscheduled");
    fireEvent.click(screen.getByRole("button", { name: "Go on as a guest" }));
    expect(auth.continueAsGuest).toHaveBeenCalledTimes(1);
    window.history.replaceState(null, "", "/");
  });

  it("a guest opens Orders with no sign-in prompt", async () => {
    show(<OrdersPage />);
    expect(screen.getByRole("heading", { name: "Orders" })).toBeTruthy();
    await waitFor(() => expect(api.orders.list).toHaveBeenCalled());
    expect(screen.queryByText(/Sign in/i)).toBeNull();
  });

  it("the header has no Sign in link; Profile goes to the account page", () => {
    show(<Header />);
    expect(screen.queryByText(/Sign in/i)).toBeNull();
    expect(screen.getByRole("link", { name: /Profile/ }).getAttribute("href")).toBe("/account");
  });
});

describe("account page", () => {
  it("a guest is offered to save the account with Google; Apple stays hidden until it is set up", async () => {
    show(<AccountPage />);
    expect(screen.queryByText(/ordering as a guest/)).toBeNull();
    expect(screen.getByRole("heading", { name: "Save your account" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Continue with Apple" })).toBeNull();
    expect(screen.queryByRole("heading", { name: "How you can sign in" })).toBeNull(); // there is nothing to add to yet
    expect(screen.queryByRole("button", { name: "Sign out" })).toBeNull();
    expect(screen.getByRole("link", { name: "Save it with your e-mail" }).getAttribute("href")).toBe("/login?new=1&next=%2Faccount");
    // Signing in to an account they have already is something else.
    const other = screen.getByRole("link", { name: "Other ways to sign in" });
    expect(other.getAttribute("href")).toBe("/login?next=%2Faccount");
    expect(other.parentElement!.textContent).toContain("Sign in to an account you already have. Orders you placed as a guest stay with the guest.");

    fireEvent.click(screen.getByRole("button", { name: "Continue with Google" }));
    await waitFor(() => expect(auth.signInWithGoogle).toHaveBeenCalledTimes(1));
  });

  it("a guest can have a name, and is still asked to save the account", () => {
    show(<AccountPage />);
    expect(screen.getByRole("heading", { name: "Your profile" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Add your name" })).toBeTruthy();
    cleanup();
    auth.user = { ...guest, displayName: "Ngozi" };
    show(<AccountPage />);
    expect(screen.getByRole("heading", { name: "Ngozi" })).toBeTruthy();
    expect(screen.getByText("N", { selector: "[aria-hidden]" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Save your account" })).toBeTruthy();
  });

  it("shows Continue with Apple when NEXT_PUBLIC_APPLE_SIGN_IN is on", async () => {
    apple = true;
    show(<AccountPage />);
    fireEvent.click(screen.getByRole("button", { name: "Continue with Apple" }));
    await waitFor(() => expect(auth.signInWithApple).toHaveBeenCalledTimes(1));
  });

  it("says why it did not work, and two presses open one window", async () => {
    auth.signInWithGoogle.mockRejectedValueOnce(new Error("Your browser blocked the sign-in window."));
    show(<AccountPage />);
    fireEvent.click(screen.getByRole("button", { name: "Continue with Google" }));
    fireEvent.click(screen.getByRole("button", { name: "Continue with Google" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Your browser blocked the sign-in window.");
    expect(auth.signInWithGoogle).toHaveBeenCalledTimes(1);
  });

  it("on every page: whoever signed in to an account they already had reads that the guest's orders stay with the guest", () => {
    const page = show(<SwitchedNote />);
    expect(page.container.textContent).toBe("");
    page.unmount();
    auth.leftGuest = true;
    show(<SwitchedNote />);
    const note = screen.getByRole("status");
    expect(note.textContent).toMatch(/You already had an account.*cart is still here.*stay with the guest/);
    expect(screen.getByRole("link", { name: "write to customer care" }).getAttribute("href")).toBe("/support");
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(auth.closeLeftGuest).toHaveBeenCalledTimes(1);
  });

  it("a saved account sees its details and Sign out, and no Save card", () => {
    auth.user = { ...guest, isAnonymous: false, displayName: "Ada Obi", email: "ada@example.com", providerData: [{ providerId: "google.com" }] };
    auth.isGuest = false;
    show(<AccountPage />);
    expect(screen.getByRole("heading", { name: "Ada Obi" })).toBeTruthy();
    expect(screen.getByText("ada@example.com")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "How you can sign in" })).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Save your account" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(auth.signOut).toHaveBeenCalled();
  });

  it("Use my location saves the browser's position as Home and shows it with Change", async () => {
    const getCurrentPosition = vi.fn((ok: PositionCallback) => ok({ coords: { latitude: 6.448, longitude: 3.4724 } } as GeolocationPosition));
    Object.defineProperty(navigator, "geolocation", { value: { getCurrentPosition }, configurable: true });
    show(<AccountPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Use my location" }));

    await waitFor(() => expect(api.me.addAddress).toHaveBeenCalledWith(expect.objectContaining({
      label: "Home", line1: "5 Admiralty Way, Lekki Phase 1, Lagos", area: "Lekki Phase 1",
      location: { lat: 6.448, lng: 3.4724 }, place_id: "ChIJ-admiralty",
    })));
    expect(api.places.reverse).toHaveBeenCalledWith({ lat: 6.448, lng: 3.4724 });
    expect(await screen.findByRole("button", { name: "Change" })).toBeTruthy();
    expect(screen.getAllByText(/5 Admiralty Way/).length).toBeGreaterThan(0);
  });

  it("changing Home by location keeps the phone number saved on the old Home", async () => {
    saved = [{ id: "a-home", label: "Home", line1: "1 Old Road", area: "Yaba", location: { lat: 6.5, lng: 3.37 }, contact_phone: "+2348031234567" }];
    const getCurrentPosition = vi.fn((ok: PositionCallback) => ok({ coords: { latitude: 6.448, longitude: 3.4724 } } as GeolocationPosition));
    Object.defineProperty(navigator, "geolocation", { value: { getCurrentPosition }, configurable: true });
    show(<AccountPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Change" }));
    fireEvent.click(screen.getByRole("button", { name: "Use my current location" }));
    expect(await screen.findByText(/Yummy Chops delivers here: 5 Admiralty Way/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Save address" }));
    // The saved Home itself is changed: there is never a second one, nor a moment without one.
    await waitFor(() => expect(api.me.updateAddress).toHaveBeenCalledWith("a-home", expect.objectContaining({
      label: "Home", line1: "5 Admiralty Way, Lekki Phase 1, Lagos", area: "Lekki Phase 1", place_id: "ChIJ-admiralty", contact_phone: "+2348031234567",
    })));
    expect(api.me.addAddress).not.toHaveBeenCalled();
  });
});
