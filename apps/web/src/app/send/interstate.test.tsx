import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import type { ReactElement, ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

/** What `/v1/config/public` answers in each test. */
let config: Record<string, unknown> = {};
const api = {
  request: vi.fn(async () => ({})),
  orders: { summary: vi.fn(async () => ({ completed_count: 0 })), checkout: vi.fn() },
  wallet: { get: vi.fn(async () => ({ enabled: false, balance_kobo: 0 })) },
  parcels: { quote: vi.fn(), book: vi.fn() },
  waybills: { quote: vi.fn(), book: vi.fn() },
};
vi.mock("@/lib/api", () => ({
  useApi: () => api,
  publicApi: {
    catalog: { publicConfig: async () => config, areas: async () => [] },
    waybills: {
      origins: async () => [{ id: "lagos", name: "Lagos", home_pickup: true, dropoff_hubs: [] }],
      destinations: async () => ({
        origin: { id: "lagos", name: "Lagos", home_pickup: true }, dropoff_hubs: [], destinations: [], max_kg_by_size: {},
      }),
    },
  },
}));
// The same user object on every render, as the real sign-in context gives (the form fills the sender in when it changes).
const user = { uid: "u1", isAnonymous: false, displayName: "Ada" };
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user, isGuest: false, loading: false }) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }), usePathname: () => "/send" }));
vi.mock("next/link", () => ({
  default: ({ href, children, className }: { href: string; children: ReactNode; className?: string }) =>
    <a href={href} className={className}>{children}</a>,
}));

const { SendForm } = await import("./send-form");
const { WaybillForm } = await import("./waybill-form");
const { LocationProvider } = await import("@/lib/location");

function show(ui: ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}><LocationProvider>{ui}</LocationProvider></QueryClientProvider>);
}

afterEach(cleanup);

describe("interstate waybills while no route can be booked (every hub and carrier is still sample data)", () => {
  it("the package form says interstate is coming soon instead of linking to a form that cannot work", async () => {
    config = { waybills: { bookable: false } };
    show(<SendForm />);
    expect(await screen.findByText(/Interstate waybills are coming soon/)).toBeTruthy();
    expect(screen.queryByText(/Book an interstate waybill/)).toBeNull();
  });

  it("the interstate page says coming soon, with a way back to same-city delivery", async () => {
    config = { waybills: { bookable: false } };
    show(<WaybillForm />);
    expect(await screen.findByText("Coming soon")).toBeTruthy();
    expect(screen.getByRole("status").textContent).toContain("Within Lagos or Enugu, you can send a package today.");
    expect(screen.getByRole("link", { name: "Send within the city" }).getAttribute("href")).toBe("/send");
    expect(screen.queryByText("Route")).toBeNull();
  });

  it("where routes can be booked, and with a server that does not say, both forms stay as they were", async () => {
    for (const answer of [{ waybills: { bookable: true } }, {}]) {
      config = answer;
      show(<SendForm />);
      expect(await screen.findByText(/Book an interstate waybill/)).toBeTruthy();
      cleanup();
      show(<WaybillForm />);
      expect(await screen.findByText("Route")).toBeTruthy();
      expect(screen.queryByText("Coming soon")).toBeNull();
      cleanup();
    }
  });
});
