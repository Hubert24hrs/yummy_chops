import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { Suspense } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/** The shop's settings (audit of 24 December 2026): what the owner is typing is never thrown away. */
const shop = {
  id: "r-main", name: "Mama Put", description: "Home cooking", avg_prep_minutes: 20, supports_pickup: true, supports_delivery: true,
  opening_hours: {
    timezone: "Africa/Lagos", closed_dates: ["2026-12-25"],
    weekly: { "0": [{ open: "09:00", close: "14:00" }, { open: "17:00", close: "22:00" }] } as Record<string, { open: string; close: string }[]>,
  },
};
const api = { partner: { menu: vi.fn(async (): Promise<object> => ({ restaurant: { ...shop }, categories: [], items: [], option_groups: [] })), settings: vi.fn(async (_rid: string, _body: Record<string, unknown>) => shop) } };
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("./location-card", () => ({ LocationCard: () => null }));

const { default: SettingsPage } = await import("./page");
const known = <T,>(value: T) => Object.assign(Promise.resolve(value), { status: "fulfilled", value });

function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(<QueryClientProvider client={qc}><Suspense fallback={<p>Loading</p>}><SettingsPage params={known({ rid: "r-main" })} /></Suspense></QueryClientProvider>);
  return qc;
}

beforeEach(() => vi.clearAllMocks());
afterEach(cleanup);

describe("shop settings", () => {
  it("keeps what is being typed when the page reads the shop again", async () => {
    const qc = show();
    fireEvent.change(await screen.findByLabelText("Description"), { target: { value: "Home cooking since 1998" } });
    // Someone else changed the shop (or the window got the focus back): the page reads it again.
    api.partner.menu.mockResolvedValueOnce({ restaurant: { ...shop, avg_prep_minutes: 25 }, categories: [], items: [], option_groups: [] });
    await qc.invalidateQueries({ queryKey: ["menu", "r-main"] });
    await waitFor(() => expect(api.partner.menu).toHaveBeenCalledTimes(2));
    await new Promise((done) => setTimeout(done, 20));
    expect((screen.getByLabelText("Description") as HTMLInputElement).value).toBe("Home cooking since 1998");
  });

  it("keeps a second opening time on the same day, which the form does not show", async () => {
    show();
    fireEvent.change(await screen.findByLabelText("Monday closing time"), { target: { value: "15:00" } });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(api.partner.settings).toHaveBeenCalled());
    expect(api.partner.settings.mock.calls[0]![1]).toMatchObject({
      opening_hours: { closed_dates: ["2026-12-25"], weekly: { "0": [{ open: "09:00", close: "15:00" }, { open: "17:00", close: "22:00" }] } },
    });
  });

  it("says what went wrong and offers to try again, instead of loading for ever", async () => {
    api.partner.menu.mockRejectedValueOnce(new Error("We couldn't reach Yummy Chops"));
    show();
    expect(await screen.findByText("We couldn't reach Yummy Chops")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /try again/i }));
    expect(await screen.findByLabelText("Description")).toBeTruthy();
  });
});
