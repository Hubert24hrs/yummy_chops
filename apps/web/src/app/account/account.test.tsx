import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const home = { id: "a1", label: "Home", line1: "5 Admiralty Way", area: "Lekki Phase 1", location: { lat: 6.4478, lng: 3.4723 }, contact_phone: null as string | null };
let saved = [home];
const profile = { allergens: ["peanuts"], dietary: ["halal"], personalisation_consent: false };
const api = {
  request: vi.fn(async (_method: string, _path: string, _init?: { body?: unknown }) => ({})),
  me: {
    profile: vi.fn(async (): Promise<typeof profile> => profile), addresses: vi.fn(async () => saved),
    updateProfile: vi.fn(async (_p: object) => profile), deleteAddress: vi.fn(),
  },
};
const user = { uid: "u1", isAnonymous: false, displayName: "Ada" };
vi.mock("@/lib/api", () => ({ useApi: () => api, useAgentsApi: () => ({}) }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user, isGuest: false, loading: false, signOut: vi.fn() }) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }), usePathname: () => "/account", useSearchParams: () => new URLSearchParams() }));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: ReactNode }) => <a href={href}>{children}</a> }));
vi.mock("@/components/whatsapp-connect", () => ({ WhatsAppConnect: () => null }));

const { default: AccountPage } = await import("./page");
const { LocationProvider } = await import("@/lib/location");

function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={qc}><LocationProvider><AccountPage /></LocationProvider></QueryClientProvider>);
}

beforeEach(() => { saved = [home]; vi.clearAllMocks(); });
afterEach(cleanup);

describe("profile page (audit of 24 December 2026)", () => {
  it("does not offer to save food preferences it could not read: that would wipe the allergies", async () => {
    api.me.profile.mockRejectedValueOnce(new Error("We couldn't reach Yummy Chops"));
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Try again" }));
    await waitFor(() => expect((screen.getByLabelText("Allergies") as HTMLInputElement).value).toBe("peanuts"));
    fireEvent.click(screen.getByRole("button", { name: /Save preferences/ }));
    await waitFor(() => expect(api.me.updateProfile).toHaveBeenCalledWith({ allergens: ["peanuts"], dietary: ["halal"], personalisation_consent: false }));
  });

  it("asks for the rider's number when the Home address has none, and keeps it there", async () => {
    show();
    fireEvent.change(await screen.findByLabelText("Phone number for the rider"), { target: { value: "0803 123 4567" } });
    fireEvent.click(screen.getByRole("button", { name: "Save number" }));
    await waitFor(() => expect(api.request).toHaveBeenCalledWith("PUT", "/v1/me/addresses/a1", {
      body: expect.objectContaining({ line1: "5 Admiralty Way", contact_phone: "+2348031234567" }),
    }));
    expect(api.request.mock.calls[0]![2]!.body).not.toHaveProperty("id");
  });

  it("says how to pay, and has no wallet", async () => {
    const alert = vi.fn();
    vi.stubGlobal("alert", alert);
    show();
    fireEvent.click(await screen.findByRole("button", { name: /Payment methods/ }));
    expect(alert).toHaveBeenCalledWith("Pay by card, bank transfer or USSD on a secure payment page. Yummy Chops never stores your card.");
    expect(document.body.textContent).not.toMatch(/wallet|pay on delivery|cash/i);
    vi.unstubAllGlobals();
  });

  it("says why an address could not be removed", async () => {
    api.me.deleteAddress.mockRejectedValueOnce(new Error("We couldn't reach Yummy Chops"));
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Remove" }));
    expect((await screen.findByRole("alert")).textContent).toBe("We couldn't reach Yummy Chops");
  });

  it("does not ask when it has one", async () => {
    saved = [{ ...home, contact_phone: "+2348035550000" }];
    show();
    expect((await screen.findAllByText(/5 Admiralty Way/)).length).toBeGreaterThan(0);
    expect(screen.queryByLabelText("Phone number for the rider")).toBeNull();
  });
});
