import { ApiError, type Order, type WaybillTracking } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const track = vi.fn();
vi.mock("@/lib/api", () => ({ publicApi: { waybills: { track: (code: string) => track(code) } } }));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a> }));
const { WaybillPanel } = await import("./waybill-panel");

const onTheRoad: WaybillTracking = {
  tracking_code: "YCW7K3P9Q2X", origin: "Lagos", destination: "Enugu", stage: "departed", label: "On the way to Enugu", step: 2,
  steps: ["Booked", "At the hub", "On the way", "Arrived", "Delivered"], eta_from: "2026-12-26", eta_to: "2026-12-27", eta_text: "Sat 26 Dec – Sun 27 Dec",
  last_mile: "collect", collection_point: null, milestones: [], delivered: false,
};
const order = (over: object = {}) => ({ id: "o1", status: "in_transit", waybill: { tracking_code: "YCW7K3P9Q2X", stage: "departed" }, ...over }) as Order;
const show = (o: Order) => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><WaybillPanel order={o} /></QueryClientProvider>,
);
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

describe("a package on the road between cities", () => {
  it("says why its way could not be read, and reads it again", async () => {
    track.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    track.mockResolvedValue(onTheRoad);
    show(order());
    expect(await screen.findByText("We couldn't reach Yummy Chops.")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Print label" }).getAttribute("href")).toBe("/orders/o1/label");
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("On the way to Enugu")).toBeTruthy();
    expect(track.mock.calls).toEqual([["YCW7K3P9Q2X"], ["YCW7K3P9Q2X"]]);
    expect(screen.getByText("On the way").closest("li")!.getAttribute("aria-current")).toBe("step");
  });

  it("tells who takes it to a hub where that is and when somebody is there, until it was brought", async () => {
    const booked = {
      tracking_code: "YCW7K3P9Q2X", stage: "awaiting_dropoff", first_mile: "dropoff",
      origin_hub_name: "Lekki hub", origin_hub_address: "9 Admiralty Way, Lekki", origin_hub_hours: "Mon–Sat, 8am–7pm",
    };
    const waits: WaybillTracking = { ...onTheRoad, stage: "awaiting_dropoff", label: "Waiting for the sender to bring it to the hub", step: 0 };
    track.mockResolvedValue(waits);
    show(order({ status: "paid", waybill: booked }));
    expect((await screen.findByText(/^Bring it to/)).textContent).toBe("Bring it to: Lekki hub, 9 Admiralty Way, Lekki (Mon–Sat, 8am–7pm).");
    cleanup();
    show(order({ status: "paid", waybill: { ...booked, origin_hub_address: "", origin_hub_hours: "" } })); // booked before we kept them
    expect((await screen.findByText(/^Bring it to/)).textContent).toBe("Bring it to: Lekki hub.");
    cleanup();
    track.mockResolvedValue(onTheRoad);
    show(order({ waybill: { ...booked, stage: "departed" } }));
    await screen.findByText("On the way to Enugu");
    expect(screen.queryByText(/Bring it to/)).toBeNull();
  });

  it("shows nothing before it is paid", () => {
    show(order({ status: "pending_payment" }));
    expect(document.body.textContent).toBe("");
    expect(track).not.toHaveBeenCalled();
  });
});
