import { ApiError } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { Suspense } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

const api = { orders: { get: vi.fn() } };
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("@/components/require-auth", () => ({ RequireAuth: ({ children }: { children: React.ReactNode }) => children }));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a> }));
const { default: LabelPage } = await import("./page");

/** A promise React's `use` reads at once (as Next.js passes already-known route params), so nothing suspends. */
const known = <T,>(value: T) => Object.assign(Promise.resolve(value), { status: "fulfilled", value });
const show = () => act(async () => {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Suspense><LabelPage params={known({ id: "o1" })} /></Suspense>
    </QueryClientProvider>,
  );
});
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

const waybill = {
  tracking_code: "WB-1", origin_city_name: "Lagos", destination_city_name: "Enugu", origin_hub_name: "Test Hub Lagos", destination_hub_name: "Test Hub Enugu",
  origin_hub_address: "1 Test Road, Lekki", origin_hub_hours: "Mon–Sat, 8am–7pm", first_mile: "dropoff", last_mile: "collect", stage: "awaiting_dropoff",
  sender: { name: "Ada Test", phone: "+2348000000003" }, recipient: { name: "Chidi Test", phone: "+2348000000004" }, size: "small", weight_kg: 2,
  category: "documents", description: "Books", carrier_name: "Test Lines",
};

describe("the label of a package", () => {
  it("says where to bring it and when somebody is there, until it is there", async () => {
    const o = { id: "o1", short_code: "ABC123", created_at: "2026-12-25T12:00:00Z" };
    api.orders.get.mockResolvedValue({ ...o, waybill });
    await show();
    expect((await screen.findByText("Bring it to:")).parentElement!.textContent).toBe("Bring it to: Test Hub Lagos, 1 Test Road, Lekki (Mon–Sat, 8am–7pm)");
    cleanup();
    for (const over of [{ stage: "at_origin_hub" }, { origin_hub_address: "", origin_hub_hours: "" }]) { // there; from before we kept the address
      api.orders.get.mockResolvedValue({ ...o, waybill: { ...waybill, ...over } });
      await show();
      expect(await screen.findByText("WB-1")).toBeTruthy();
      expect(screen.queryByText("Bring it to:")).toBeNull();
      cleanup();
    }
  });

  it("says why the order could not be read, and reads it again", async () => {
    api.orders.get.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    api.orders.get.mockResolvedValue({ id: "o1", waybill: null });
    await show();
    expect(await screen.findByText("We couldn't reach Yummy Chops.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("This order has no waybill label.")).toBeTruthy(); // that one never gets a label
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
  });

  it("leads on when there is no such order for this account", async () => {
    api.orders.get.mockRejectedValue(new ApiError(404, "not_found", "Order not found"));
    await show();
    expect(await screen.findByText("We can't find this order")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Orders" }).getAttribute("href")).toBe("/orders");
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
  });
});
