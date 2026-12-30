import { ApiError } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/** The package form (audit of 24 December 2026): exact addresses, and prices that stay true to what was typed. */
const quote = {
  id: "q1", distance_km: 1.2, details: { dropoff: { name: "Ngozi" } }, scheduled_for: null,
  estimated_delivery_at: "2026-12-24T12:00:00Z", expires_at: "2026-12-24T11:30:00Z",
  breakdown: { delivery_fee_kobo: 100_000, service_fee_kobo: 10_000, vat_kobo: 8_250, total_kobo: 118_250 },
};
const chevron = {
  place: { place_id: "p-chevron", formatted_address: "14 Chevron Drive", area: "Lekki Phase 1", city: "lagos", location: { lat: 6.4409, lng: 3.5362 }, precision: "rooftop" },
  serviceable: true,
};
/** Where the browser is sent to pay. */
const goTo = vi.fn();
const api = {
  request: vi.fn(async () => ({})),
  orders: {
    checkout: vi.fn(async (id: string, _key: string) => ({
      order_id: id, status: "pending_payment", provider: "paystack", reference: "ref-1", authorization_url: `https://checkout.test/${id}`,
      amount_kobo: 118_250, payment_status: "pending",
    })),
  },
  parcels: { quote: vi.fn(async (_body: Record<string, any>) => quote), book: vi.fn(async (_quote: string, _key: string) => ({ id: "o1" })) },
  places: {
    suggestions: vi.fn(async (q: string) => ({ suggestions: [{ place_id: "p-chevron", title: "14 Chevron Drive", subtitle: "Lekki", query: q }] })),
    details: vi.fn(async () => chevron), reverse: vi.fn(async () => chevron),
  },
};
vi.mock("@/lib/api", () => ({
  useApi: () => api,
  publicApi: { catalog: { publicConfig: async () => ({}), areas: async () => { throw new Error("offline"); } }, waybills: { origins: async () => [] } },
}));
const user = { uid: "u1", isAnonymous: false, displayName: "Ada" };
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user, isGuest: false, loading: false }) }));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: ReactNode }) => <a href={href}>{children}</a> }));
/** Another page of the website, instead of the form. */
const replace = vi.fn();
const router = { replace };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

const { SendForm } = await import("./send-form");
const { LocationProvider } = await import("@/lib/location");

function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}><LocationProvider><SendForm /></LocationProvider></QueryClientProvider>);
}
const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const stops = () => screen.getAllByRole("region", { name: /Pickup|Drop-off/ });

function fillIn() {
  const [pickup, dropoff] = stops();
  fireEvent.change(within(pickup!).getByLabelText("Street address and landmark"), { target: { value: "5 Admiralty Way" } });
  type("Sender phone", "08031234567");
  fireEvent.change(within(dropoff!).getByLabelText("Area"), { target: { value: "Lekki Phase 1" } });
  fireEvent.change(within(dropoff!).getByLabelText("Street address and landmark"), { target: { value: "14 Chevron Drive" } });
  type("Recipient name", "Ngozi");
  type("Recipient phone", "08037654321");
}
const seePrice = () => fireEvent.click(screen.getByRole("button", { name: "See price" }));

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal("location", Object.assign(new URL("http://localhost:3000/send"), { assign: goTo }));
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("sending a package", () => {
  it("prices the exact address, not the middle of the neighbourhood", async () => {
    show();
    fillIn();
    const [, dropoff] = stops();
    fireEvent.change(within(dropoff!).getByRole("combobox", { name: /exact address/i }), { target: { value: "14 Chevron" } });
    fireEvent.mouseDown(await screen.findByRole("option", { name: /14 Chevron Drive/ }));
    expect(await within(dropoff!).findByText(/Exact place set/)).toBeTruthy();
    seePrice();
    await waitFor(() => expect(api.parcels.quote).toHaveBeenCalled());
    const asked = api.parcels.quote.mock.calls[0]![0];
    expect(asked.dropoff.location).toEqual({ lat: 6.4409, lng: 3.5362 });
    expect(asked.pickup.location).toEqual({ lat: 6.4478, lng: 3.4723 });
  });

  it("choosing another area lets the exact place go", async () => {
    show();
    fillIn();
    const [, dropoff] = stops();
    fireEvent.change(within(dropoff!).getByRole("combobox", { name: /exact address/i }), { target: { value: "14 Chevron" } });
    fireEvent.mouseDown(await screen.findByRole("option", { name: /14 Chevron Drive/ }));
    await within(dropoff!).findByText(/Exact place set/);
    fireEvent.change(within(dropoff!).getByLabelText("Area"), { target: { value: "Yaba" } });
    seePrice();
    await waitFor(() => expect(api.parcels.quote).toHaveBeenCalled());
    expect(api.parcels.quote.mock.calls[0]![0].dropoff.location).toEqual({ lat: 6.5095, lng: 3.3711 });
  });

  it("refuses a phone number that can't be one at its field, and sends a good one as the network knows it", async () => {
    show();
    fillIn();
    type("Sender phone", "08011111");
    seePrice();
    expect((await screen.findByRole("alert")).textContent).toBe("Enter a Nigerian phone number, like 0803 000 0000 or +234 803 000 0000");
    expect(document.activeElement).toBe(screen.getByLabelText("Sender phone"));
    expect(api.parcels.quote).not.toHaveBeenCalled();
    type("Sender phone", "803 123 4567");
    expect(screen.queryByRole("alert")).toBeNull();
    seePrice();
    await waitFor(() => expect(api.parcels.quote).toHaveBeenCalled());
    expect(api.parcels.quote.mock.calls[0]![0].pickup.phone).toBe("+2348031234567");
    expect(api.parcels.quote.mock.calls[0]![0].dropoff.phone).toBe("+2348037654321");
  });

  it("instructions typed after the price are not lost", async () => {
    show();
    fillIn();
    seePrice();
    await screen.findByRole("button", { name: /Book & pay/ });
    const [, dropoff] = stops();
    fireEvent.change(within(dropoff!).getByLabelText("Instructions for the rider (optional)"), { target: { value: "Call at the gate" } });
    seePrice(); // the booking is made from the priced request, so it is asked for again
    await waitFor(() => expect(api.parcels.quote).toHaveBeenCalledTimes(2));
    expect(api.parcels.quote.mock.calls[1]![0].dropoff.instructions).toBe("Call at the gate");
  });

  it("a price that comes after something was changed is not shown: the package would be booked as it was then", async () => {
    let answer: (price: typeof quote) => void = () => undefined;
    api.parcels.quote.mockImplementationOnce(() => new Promise((done) => { answer = done; }));
    show();
    fillIn();
    seePrice();
    await waitFor(() => expect(api.parcels.quote).toHaveBeenCalledTimes(1));
    type("Recipient phone", "08039999999");
    await act(async () => answer(quote));
    expect(screen.queryByRole("button", { name: /Book & pay/ })).toBeNull();
    seePrice();
    expect(await screen.findByRole("button", { name: /Book & pay/ })).toBeTruthy();
    expect(api.parcels.quote.mock.calls[1]![0].dropoff.phone).toContain("9999999");
  });

  it("a pickup for later is sent as that time in Nigeria, whatever the device is set to", async () => {
    show();
    fillIn();
    type("Scheduled pickup time", "2026-12-27T10:00");
    expect(screen.getByText(/between 7am and 9pm, Nigerian time/)).toBeTruthy();
    seePrice();
    await waitFor(() => expect(api.parcels.quote).toHaveBeenCalled());
    expect(api.parcels.quote.mock.calls[0]![0].scheduled_for).toBe("2026-12-27T09:00:00.000Z");
  });

  it("says on which day it is there, when that is not today", async () => {
    vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-24T11:00:00Z") });
    api.parcels.quote.mockResolvedValueOnce({ ...quote, scheduled_for: "2026-12-27T09:00:00Z" as never, estimated_delivery_at: "2026-12-27T10:15:00Z" });
    show();
    fillIn();
    seePrice();
    expect(await screen.findByText(/^Scheduled pickup · delivered around 27 Dec,? 11:15 AM · price held until 12:30 PM$/)).toBeTruthy();
  });

  it("is booked and paid for on the payment page, with nothing collected at the door", async () => {
    show();
    expect(screen.queryByRole("checkbox")).toBeNull();
    fillIn();
    seePrice();
    const book = await screen.findByRole("button", { name: "Book & pay ₦1,182.50" });
    expect(api.parcels.quote.mock.calls[0]![0]).not.toHaveProperty("cod_amount_kobo");
    expect(screen.getByText("Card, bank transfer or USSD on a secure payment page")).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/wallet|cash/i);
    fireEvent.click(book);
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/o1"));
    expect(api.parcels.book).toHaveBeenCalledWith("q1", expect.stringMatching(/^parcel-/));
    expect(api.orders.checkout).toHaveBeenCalledWith("o1", expect.stringMatching(/^checkout-/));
  });

  it("when paying can't start, the booking's own page offers it: a change in the form would be a second booking", async () => {
    show();
    fillIn();
    seePrice();
    api.orders.checkout.mockRejectedValueOnce(new ApiError(502, "provider_unavailable", "The payment page did not open. Please try again."));
    fireEvent.click(await screen.findByRole("button", { name: /Book & pay/ }));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/orders/o1"));
    expect(goTo).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: /Book & pay/ })).toHaveProperty("disabled", true); // until that page is there
    expect(api.parcels.book).toHaveBeenCalledTimes(1);
  });

  it("so it does when they come back from the payment page to the form as it was", async () => {
    show();
    fillIn();
    seePrice();
    fireEvent.click(await screen.findByRole("button", { name: /Book & pay/ }));
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/o1"));
    expect(replace).not.toHaveBeenCalled();
    fireEvent(window, new Event("pageshow"));
    expect(replace).toHaveBeenCalledWith("/orders/o1");
  });

  it("an expired price is asked for again instead of being sent for ever", async () => {
    show();
    fillIn();
    seePrice();
    const book = await screen.findByRole("button", { name: /Book & pay/ });
    api.parcels.book.mockRejectedValueOnce(new ApiError(409, "quote_expired", "This price has expired"));
    fireEvent.click(book);
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByRole("button", { name: "See price" })).toBeTruthy();
  });

  it("a blocked account hears why, and can write to our team", async () => {
    show();
    fillIn();
    seePrice();
    const text = "Your account can't place orders right now. Please write to us under Help, or to customercare@yummy247.com.";
    api.parcels.book.mockRejectedValueOnce(new ApiError(403, "account_blocked", text));
    fireEvent.click(await screen.findByRole("button", { name: /Book & pay/ }));
    expect(await screen.findByText(text)).toBeTruthy();
    expect(screen.getByRole("link", { name: "Write to Support" }).getAttribute("href")).toBe("/support");
  });
});
