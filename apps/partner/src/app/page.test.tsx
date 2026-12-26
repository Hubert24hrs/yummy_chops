import { ApiError } from "@gudmeal/api-client";
import { onlineManager, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

/** Where a partner starts: the shops and branches of the account. */
const branch = (id: string, area: string) => ({ role: "owner", restaurant: { id, name: "Ofada Hub", area } });
const goTo = vi.fn();
const api = { partner: { restaurants: vi.fn(async () => [branch("r1", "Ikeja"), branch("r2", "Lekki")]), orders: vi.fn(async () => []) } };
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: { uid: "u1" }, loading: false, signOut: vi.fn() }) }));
vi.mock("next/navigation", () => ({ usePathname: () => "/", useRouter: () => ({ push: goTo, replace: vi.fn() }) }));

const { default: Home } = await import("./page");
const show = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retryDelay: 1 } } })}><Home /></QueryClientProvider>);

afterEach(() => {
  cleanup();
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

  it("tells somebody without a shop what to do, whatever kind of shop it is", async () => {
    api.partner.restaurants.mockImplementationOnce(async () => []);
    show();
    expect(await screen.findByText("No shop or restaurant is linked to this account")).toBeTruthy();
    // Owners can't add anybody themselves.
    expect(screen.getByText("Our team adds people to a shop: its owner can ask for you under Help. Or apply as a new partner.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Sign out" })).toBeTruthy();
  });
});
