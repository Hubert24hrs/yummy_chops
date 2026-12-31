import { ApiError } from "@gudmeal/api-client";
import { onlineManager, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

/** Where a partner starts: the shops and branches of the account. */
const branch = (id: string, area: string, over = {}) =>
  ({ role: "owner", restaurant: { id, name: "Ofada Hub", area, status: "active", is_accepting_orders: true, ...over } });
const goTo = vi.fn();
const signOut = vi.fn(async () => {});
const api = { partner: { restaurants: vi.fn(async () => [branch("r1", "Ikeja"), branch("r2", "Lekki")]), orders: vi.fn(async () => []) } };
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: { uid: "u1", email: "chidi@example.com" }, loading: false, signOut }) }));
vi.mock("next/navigation", () => ({ usePathname: () => "/", useRouter: () => ({ push: goTo, replace: vi.fn() }) }));

const { default: Home } = await import("./page");
const show = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retryDelay: 1 } } })}><Home /></QueryClientProvider>);

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  onlineManager.setOnline(true);
  vi.clearAllMocks();
});

describe("choosing a shop", () => {
  it("says that the list can't be read, not that the account has no shop", async () => {
    onlineManager.setOnline(false);
    api.partner.restaurants.mockRejectedValue(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    show();
    expect(await screen.findByText("We couldn't reach Yummy Chops.")).toBeTruthy();
    expect(screen.queryByText(/linked to this account/)).toBeNull();
    api.partner.restaurants.mockImplementation(async () => [branch("r1", "Ikeja"), branch("r2", "Lekki")]);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    fireEvent.click(await screen.findByRole("button", { name: /Lekki/ }));
    expect(goTo).toHaveBeenCalledWith("/r/r2/orders");
  });

  it("says which shops customers can't order from, and lets somebody with several of them sign out", async () => {
    vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-28T09:20:00Z") }); // 10:20 in Lagos
    api.partner.restaurants.mockImplementation(async () => [
      branch("r1", "Ikeja"), branch("r2", "Lekki", { is_accepting_orders: false, paused_until: "2026-12-28T09:45:00Z" }),
      branch("r3", "Yaba", { is_accepting_orders: false }), branch("r4", "Surulere", { status: "pending", is_accepting_orders: false }),
      branch("r5", "Ogui", { status: "suspended" }),
    ]);
    show();
    const about = async (area: string) => (await screen.findByRole("button", { name: new RegExp(area) })).textContent;
    expect(await about("Ikeja")).toBe("Ofada HubIkejaowner"); // customers can order: nothing to say
    expect(await about("Lekki")).toBe("Ofada HubLekkiPaused until 10:45 AMowner");
    expect(await about("Yaba")).toBe("Ofada HubYabaPausedowner");
    expect(await about("Surulere")).toBe("Ofada HubSurulereNot open for orders yetowner");
    expect(await about("Ogui")).toBe("Ofada HubOguiSuspendedowner");
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(signOut).toHaveBeenCalledTimes(1));
  });

  it("tells somebody without a shop which account it is and what to do, whatever kind of shop it is", async () => {
    api.partner.restaurants.mockImplementationOnce(async () => []);
    show();
    expect(await screen.findByText("No shop or restaurant is linked to this account")).toBeTruthy();
    expect(screen.getByText("You are signed in as chidi@example.com. Sign in with the account that the shop applied with. "
      + "If you work there, its owner can ask our team under Help to add you.")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Register it on the Yummy Chops website" }).getAttribute("href")).toBe("https://yummy247.com/partner-with-us");
    expect(screen.getByRole("button", { name: "Sign out" })).toBeTruthy();
  });
});
