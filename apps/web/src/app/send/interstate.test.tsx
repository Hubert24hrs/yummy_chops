import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ApiError } from "@gudmeal/api-client";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactElement, ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/** What `/v1/config/public` answers in each test. */
let config: Record<string, unknown> = {};
/** The cities packages can be sent from (`/v1/waybills/origins`) in each test. */
const LAGOS = { id: "lagos", name: "Lagos", home_pickup: true, dropoff_hubs: [] };
let origins = [LAGOS];
const destinations = vi.fn(async (origin: string) => ({
  origin: { id: origin, name: origin, home_pickup: true }, dropoff_hubs: [], destinations: [], max_kg_by_size: {},
}));
/** Where the browser is sent to pay. */
const goTo = vi.fn();
/** Another page of the website, instead of the form. */
const replace = vi.fn();
const router = { replace };
vi.mock("next/navigation", () => ({ useRouter: () => router }));
const api = {
  request: vi.fn(async () => ({})),
  orders: {
    checkout: vi.fn(async (id: string, _key: string) => ({
      order_id: id, status: "pending_payment", provider: "paystack", reference: "ref-1", authorization_url: `https://checkout.test/${id}`,
      amount_kobo: 559_000, payment_status: "pending",
    })),
  },
  parcels: { quote: vi.fn(), book: vi.fn() },
  waybills: { quote: vi.fn(), book: vi.fn() },
};
vi.mock("@/lib/api", () => ({
  useApi: () => api,
  publicApi: {
    catalog: { publicConfig: async () => config, areas: async () => [] },
    waybills: {
      origins: async () => origins,
      destinations: (origin: string) => destinations(origin),
    },
  },
}));
// The same user object on every render, as the real sign-in context gives (the form fills the sender in when it changes).
const user = { uid: "u1", isAnonymous: false, displayName: "Ada" };
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user, isGuest: false, loading: false }) }));
vi.mock("next/link", () => ({
  default: ({ href, children, className }: { href: string; children: ReactNode; className?: string }) =>
    <a href={href} className={className}>{children}</a>,
}));

const { SendForm } = await import("./send-form");
const { WaybillForm } = await import("./waybill-form");
const { default: SendPage } = await import("./page");
const { LocationProvider } = await import("@/lib/location");

function show(ui: ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}><LocationProvider>{ui}</LocationProvider></QueryClientProvider>);
}

/** For the first page of the file: a busy computer takes longer over it than the usual second. */
const patient = { timeout: 8000 };

beforeEach(() => vi.stubGlobal("location", Object.assign(new URL("http://localhost:3000/send?mode=interstate"), { assign: goTo })));
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("interstate waybills while no route can be booked (every hub and carrier is still sample data)", () => {
  it("the package form says interstate is coming soon instead of linking to a form that cannot work", async () => {
    config = { waybills: { bookable: false } };
    show(<SendForm />);
    expect(await screen.findByText(/Interstate waybills are coming soon/, {}, patient)).toBeTruthy();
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

  it("the two kinds of delivery are large enough to press", async () => {
    config = { waybills: { bookable: false } };
    show(await SendPage({ searchParams: Promise.resolve({ mode: "interstate" }) }));
    expect(await screen.findByText("Coming soon")).toBeTruthy();
    for (const name of ["Within the city", "Interstate"]) expect(screen.getByRole("link", { name }).className).toMatch(/\bmin-h-11\b/);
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

  it("starts from the first open city when nothing can be sent from Lagos yet", async () => {
    // With one city in the list, picking it again fires no change: the form has to start there by itself.
    config = { waybills: { bookable: true } };
    origins = [{ ...LAGOS, id: "enugu", name: "Enugu" }];
    destinations.mockClear();
    show(<WaybillForm />);
    await screen.findByText("Route");
    await waitFor(() => expect(destinations).toHaveBeenCalledWith("enugu"));
    expect((screen.getByLabelText("From") as HTMLSelectElement).value).toBe("enugu");
    origins = [LAGOS];
  });

  /** The form for a parcel to Abuja, filled in as far as its price. */
  async function filledIn() {
    config = { waybills: { bookable: true } };
    destinations.mockResolvedValueOnce({
      origin: { id: "lagos", name: "Lagos", home_pickup: true }, dropoff_hubs: [], max_kg_by_size: {},
      destinations: [{ city: "abuja", name: "Abuja", from_kobo: 500_000, transit_days: [1, 2], door_delivery: true, collection_hubs: [] }],
    } as never);
    api.waybills.quote.mockResolvedValue({
      id: "q1", eta_text: "in 2 days", breakdown: { linehaul_fee_kobo: 500_000, service_fee_kobo: 20_000, delivery_fee_kobo: 0, vat_kobo: 39_000, total_kobo: 559_000 },
      details: { origin_city_name: "Lagos", destination_city_name: "Abuja", weight_kg: 1, first_mile: "dropoff", last_mile: "collect", origin_hub_name: "Ikeja hub", destination_hub_name: "Utako hub", carrier_name: "GUO Logistics" },
    });
    show(<WaybillForm />);
    await screen.findByRole("option", { name: /Abuja/ });
    fireEvent.change(screen.getByLabelText("To"), { target: { value: "abuja" } });
    fireEvent.click(screen.getByRole("radio", { name: /drop it at a hub/ }));
    fireEvent.click(screen.getByRole("radio", { name: /Collect at a hub/ }));
    for (const [label, value] of [["Sender name", "Ada Obi"], ["Sender phone", "08031234567"], ["Recipient name", "Bola"], ["Recipient phone", "08035550000"]] as const) {
      fireEvent.change(screen.getByLabelText(label), { target: { value } });
    }
  }

  it("a price that ran out is asked for again, and a real carrier is never called a sample", async () => {
    await filledIn();
    api.waybills.book.mockRejectedValueOnce(new ApiError(409, "quote_expired", "Your price quote expired; please get a new price"));
    fireEvent.click(screen.getByRole("button", { name: "See price" }));
    fireEvent.click(await screen.findByRole("button", { name: /Book & pay/ }));
    expect((await screen.findByRole("alert")).textContent).toContain("get a new price");
    expect(await screen.findByRole("button", { name: "See price" })).toBeTruthy(); // not the same refused price again
    fireEvent.click(screen.getByRole("button", { name: "See price" }));
    expect((await screen.findByText(/Carried by GUO Logistics/)).textContent).not.toContain("sample");

    // Booked at the new price: on to the payment page.
    expect(screen.getByText("Card, bank transfer or USSD on a secure payment page")).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/wallet|cash/i);
    // An account that may not order hears why, and where to write.
    api.waybills.book.mockRejectedValueOnce(new ApiError(403, "account_blocked", "Your account can't place orders right now."));
    fireEvent.click(screen.getByRole("button", { name: "Book & pay ₦5,590" }));
    expect((await screen.findByRole("link", { name: "Write to Support" })).getAttribute("href")).toBe("/support");
    expect(screen.getByRole("alert").textContent).toContain("Your account can't place orders right now.");
    api.waybills.book.mockResolvedValueOnce({ id: "o7" });
    fireEvent.click(screen.getByRole("button", { name: "Book & pay ₦5,590" }));
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/o7"));
    expect(replace).not.toHaveBeenCalled();
  });

  it("a price that comes after something was changed is not shown: the parcel would be booked as it was then", async () => {
    await filledIn();
    let answer: () => void = () => undefined;
    const price = await api.waybills.quote();
    api.waybills.quote.mockClear();
    api.waybills.quote.mockImplementationOnce(() => new Promise((done) => { answer = () => done(price); }));
    fireEvent.click(screen.getByRole("button", { name: "See price" }));
    await waitFor(() => expect(api.waybills.quote).toHaveBeenCalledTimes(1));
    fireEvent.change(screen.getByLabelText("Recipient name"), { target: { value: "Chika" } });
    await act(async () => answer());
    expect(screen.queryByRole("button", { name: /Book & pay/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "See price" }));
    expect(await screen.findByRole("button", { name: /Book & pay/ })).toBeTruthy();
    expect(api.waybills.quote.mock.calls[1]![0].recipient.name).toBe("Chika");
  });

  it("when paying can't start, the waybill's own page offers it: a change in the form would be a second booking", async () => {
    await filledIn();
    fireEvent.click(screen.getByRole("button", { name: "See price" }));
    api.waybills.book.mockResolvedValueOnce({ id: "o8" });
    api.orders.checkout.mockRejectedValueOnce(new ApiError(502, "provider_unavailable", "The payment page did not open. Please try again."));
    fireEvent.click(await screen.findByRole("button", { name: "Book & pay ₦5,590" }));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/orders/o8"));
    expect(goTo).not.toHaveBeenCalledWith("https://checkout.test/o8");
  });
});
