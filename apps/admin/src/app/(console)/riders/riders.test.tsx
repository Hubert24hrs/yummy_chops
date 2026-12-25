import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

const rider = (uid: string, name: string, status: string) => ({
  uid, name, status, vehicle: "motorcycle", is_online: false, active_order_ids: [], completed_deliveries: 0, rating: 5, acceptance_rate: 1,
  last_location_at: null,
});
const api = {
  admin: {
    riders: vi.fn(async () => [rider("r1", "Ada New", "pending"), rider("r2", "Bayo Out", "suspended"), rider("r3", "Chidi On", "active")]),
    setRiderStatus: vi.fn(async (_uid: string, _status: string, _reason: string) => undefined),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("./live-map", () => ({ LiveRidersMap: () => null }));

const { default: RidersPage } = await import("./page");
const row = async (name: string) => within((await screen.findByText(name)).closest("tr")!);

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("sends the team to the ID card of a new rider, and brings back only one who was suspended", async () => {
  render(<QueryClientProvider client={new QueryClient()}><RidersPage /></QueryClientProvider>);
  const fresh = await row("Ada New");
  expect(fresh.getByRole("link", { name: "Check the ID card" }).getAttribute("href")).toBe("/rider-kyc");
  expect(fresh.queryByRole("button")).toBeNull();
  expect((await row("Chidi On")).getByRole("button", { name: "Suspend" })).toBeTruthy();

  vi.spyOn(window, "prompt").mockReturnValue("Back from leave");
  fireEvent.click((await row("Bayo Out")).getByRole("button", { name: "Activate" }));
  await waitFor(() => expect(api.admin.setRiderStatus).toHaveBeenCalledWith("r2", "active", "Back from leave"));
});
