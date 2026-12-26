import { ApiError, type LiveRider } from "@gudmeal/api-client";
import { onlineManager, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

const RIDER: LiveRider = {
  rider_id: "r1", name: "Chidi Okafor", vehicle: "bike", location: { lat: 6.6018, lng: 3.3515 }, located_at: "2026-12-26T12:00:00Z",
  precision: "precise", on_delivery: true, active_order_ids: ["o1"], zone_id: "lagos-mainland",
};
const api = {
  admin: {
    liveRiders: vi.fn(async (): Promise<LiveRider[]> => [RIDER]),
    mapsStatus: vi.fn(async () => ({ provider: "local", routes: "estimate", traffic_aware: false, live_eta_refresh_seconds: 60, requests_today: 0, daily_cap: 0 })),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));

const { LiveRidersMap } = await import("./live-map");
function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><LiveRidersMap /></QueryClientProvider>);
  return qc;
}
const down = () => api.admin.liveRiders.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));

afterEach(() => { cleanup(); vi.clearAllMocks(); onlineManager.setOnline(true); });

it("keeps the riders on the map when a later look fails, and says that they may be old", async () => {
  const qc = show();
  expect(await screen.findByRole("button", { name: /^Chidi Okafor · bike/ })).toBeTruthy();
  down();
  await act(() => qc.refetchQueries({ queryKey: ["riders-live"] }));
  expect((await screen.findByRole("status")).textContent).toBe("This map can't be checked right now. Trying again…");
  expect(screen.getByRole("button", { name: /^Chidi Okafor · bike/ })).toBeTruthy();
  expect(screen.getByText("1 on delivery")).toBeTruthy();
});

it("says that nobody is online only when it knows it", async () => {
  onlineManager.setOnline(false); // nothing can be asked yet
  show();
  expect(await screen.findByRole("button", { name: "Try again" })).toBeTruthy();
  expect(screen.queryByText(/No riders online/)).toBeNull();
  down();
  act(() => onlineManager.setOnline(true));
  expect(await screen.findByText("We couldn't reach Yummy Chops.")).toBeTruthy();
  api.admin.liveRiders.mockResolvedValueOnce([]);
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("No riders online in Lagos right now.")).toBeTruthy();
});
