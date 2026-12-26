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

describe("the label of a package", () => {
  it("says why the order could not be read, and reads it again", async () => {
    api.orders.get.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    api.orders.get.mockResolvedValue({ id: "o1", waybill: null });
    await show();
    expect(await screen.findByText("We couldn't reach Yummy Chops.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("This order has no waybill label.")).toBeTruthy(); // that one never gets a label
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
  });
});
