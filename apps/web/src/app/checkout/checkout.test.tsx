import { ApiError, directionsUrl, type Quote, type QuoteRequest } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/** Where the browser is sent to pay. */
const goTo = vi.fn();
const push = vi.fn();
const replace = vi.fn();
let quotes = 0;
/** Which shop each quote was for. */
const quoteShop = new Map<string, string>();
const quoteFor = (req: QuoteRequest): Quote => ({
  id: (() => { const id = `q${++quotes}`; quoteShop.set(id, req.restaurant_id); return id; })(), restaurant_id: req.restaurant_id, restaurant_name: "Ofada Hub",
  lines: [{
    item_id: "ofada", name: "Ofada rice", kind: "main", quantity: 1, unit_price_kobo: 350_000, options_unit_price_kobo: 0,
    line_total_kobo: 350_000, selections: [], selection_labels: [], notes: null,
  }],
  breakdown: {
    subtotal_kobo: 350_000, delivery_fee_kobo: 80_000, service_fee_kobo: 20_000, small_order_fee_kobo: 0, vat_kobo: 0,
    discount_kobo: 0, total_kobo: 450_000, discount_funded_by: null, voucher_code: null,
  },
  fulfillment: req.fulfillment, delivery_address: req.delivery_address ?? null, distance_km: 2, eta_minutes: 30,
  estimated_delivery_at: "2026-11-24T12:30:00Z", scheduled_for: req.scheduled_for ?? null, created_at: "2026-11-24T12:00:00Z", expires_at: "2026-11-24T12:10:00Z",
});
/** A shop as it comes with its menu. */
const shopWith = (over: object) => ({ restaurant: { id: "r1", name: "Ofada Hub", supports_delivery: true, supports_pickup: true, ...over }, sections: [] });
const api = {
  me: {
    addresses: vi.fn(async () => [] as object[]), addAddress: vi.fn(async (a: object) => ({ id: "a1", ...a })),
    updateAddress: vi.fn(async (id: string, a: object) => ({ id, ...a })),
  },
  rewards: { vouchers: vi.fn(async () => [] as object[]), applyReferral: vi.fn(async (_code: string) => ({ applied: true, voucher: null as object | null })) },
  orders: {
    list: vi.fn(async () => [] as object[]),
    quote: vi.fn(async (req: QuoteRequest) => quoteFor(req)),
    create: vi.fn(async (_quote: string, _key: string, _channel: string, _phone?: string) => ({ id: "o1" })),
    checkout: vi.fn(async (orderId: string, _key: string) => ({
      order_id: orderId, status: "pending_payment", provider: "paystack", reference: `ref-${orderId}`,
      authorization_url: `https://checkout.test/${orderId}`, amount_kobo: 450_000, payment_status: "pending",
    })),
    checkoutMany: vi.fn(async (orderIds: string[], _key: string) => ({
      order_ids: orderIds, provider: "paystack", reference: "ref-cart", authorization_url: "https://checkout.test/cart",
      amount_kobo: 900_000, currency: "NGN", payment_status: "pending", orders: [],
    })),
    getQuote: vi.fn(async (id: string) => ({ id, order_id: null as string | null })),
    get: vi.fn(async (id: string) => ({ id, status: "pending_payment", payment: { reference: null as string | null } })),
    cancel: vi.fn(async (id: string, _why?: string) => ({ id, status: "cancelled" })),
  },
  payments: { verify: vi.fn(async (reference: string) => ({ reference, status: "pending" })) },
  places: { suggestions: vi.fn(async () => ({ suggestions: [] })), details: vi.fn(), reverse: vi.fn() },
  plus: { get: vi.fn(async () => ({ member: false, membership: null, plan: { enabled: true } })) },
  catalog: { restaurant: vi.fn(async (id: string): Promise<object> => shopWith({ id })), publicConfig: vi.fn(async () => ({})) },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));
// A guest (ADR-0032): checkout works with no sign-in.
const me = { uid: "u1" };
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: { uid: me.uid, isAnonymous: true }, isGuest: true, loading: false }) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace }), usePathname: () => "/checkout" }));
vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode; "aria-label"?: string }) =>
    <a href={href} aria-label={rest["aria-label"]}>{children}</a>,
}));

const { default: CheckoutPage } = await import("./page");
const { CartProvider, useCart } = await import("@/lib/cart");
const { LocationProvider } = await import("@/lib/location");
const { ordersPaidTogether } = await import("@/components/payment-page");
const { forgetTypedAddress } = await import("@/lib/address");

/** What the cart page would say. */
const Notice = () => <output data-testid="notice">{JSON.stringify(useCart().notice)}</output>;
function show(qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })) {
  return render(
    <QueryClientProvider client={qc}><LocationProvider><CartProvider><CheckoutPage /><Notice /></CartProvider></LocationProvider></QueryClientProvider>,
  );
}
const notice = () => JSON.parse(screen.getByTestId("notice").textContent!) as { text: string; keys: string[] } | null;

/** Types into a field one letter at a time, as a person does. */
function type(label: string, text: string) {
  const field = screen.getByLabelText(label);
  for (let i = 1; i <= text.length; i++) fireEvent.change(field, { target: { value: text.slice(0, i) } });
}
const payButton = () => screen.getByRole("button", { name: /^Pay to order/ }) as HTMLButtonElement;
const ready = { timeout: 30_000 }; // a busy computer draws this page slowly
const canPay = () => waitFor(() => expect(payButton().disabled).toBe(false), ready);
/** What stands beside the Pay button. */
const bar = () => within(payButton().parentElement!);
const region = (name: string) => within(screen.getByRole("region", { name }));
const sheet = () => within(screen.getByRole("dialog"));

const line = (restaurant_id: string, restaurant_name: string, item_id: string, name: string, quantity = 1, notes?: string) => ({
  key: `${restaurant_id}/${item_id}##${notes ?? ""}`, restaurant_id, restaurant_name, item_id, name, unit_price_kobo: 350_000, quantity,
  selections: [], selection_labels: [], ...(notes ? { notes } : {}),
});
const saveCart = (items: ReturnType<typeof line>[]) => window.localStorage.setItem("gudmeal.cart.v2", JSON.stringify({ items }));
const home = {
  id: "a1", label: "Home", line1: "5 Admiralty Way", area: "Lekki Phase 1", location: { lat: 6.4478, lng: 3.4723 }, contact_phone: "08030000000",
};

/** Opens a row's sheet, fills it in, then closes it with its own button. */
function inSheet(row: RegExp, fill: () => void, done = /^(Save|Done)$/) {
  fireEvent.click(screen.getByRole("button", { name: row }));
  fill();
  fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: done }));
}

/** The browser's location permission and position (Ikeja by default: far from Lekki). */
function browserLocation(state: PermissionState, at = { latitude: 6.6018, longitude: 3.3515 }) {
  const getCurrentPosition = vi.fn((ok: PositionCallback) => ok({ coords: at } as GeolocationPosition));
  Object.defineProperty(navigator, "permissions", { configurable: true, value: { query: vi.fn(async () => ({ state })) } });
  Object.defineProperty(navigator, "geolocation", { configurable: true, value: { getCurrentPosition } });
  return getCurrentPosition;
}

beforeEach(() => {
  vi.stubGlobal("location", Object.assign(new URL("http://localhost:3000/checkout"), { assign: goTo }));
  quotes = 0;
  quoteShop.clear();
  saveCart([line("r1", "Ofada Hub", "ofada", "Ofada rice")]);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
  window.localStorage.clear();
  window.sessionStorage.clear();
  me.uid = "u1";
  Reflect.deleteProperty(navigator, "permissions");
  Reflect.deleteProperty(navigator, "geolocation");
  api.me.addresses.mockImplementation(async () => []);
  api.orders.list.mockImplementation(async () => []);
  api.orders.create.mockImplementation(async () => ({ id: "o1" }));
  api.orders.quote.mockImplementation(async (req) => quoteFor(req));
  api.catalog.restaurant.mockImplementation(async (id) => shopWith({ id }));
});

describe("checkout", () => {
  it("a guest checks out with no sign-in prompt", async () => {
    show();
    expect(await screen.findByText(/1 product from/)).toBeTruthy();
    expect(screen.queryByText(/Sign in/i)).toBeNull();
  });

  it("says how to pay in one line: nothing to choose, and no wallet or cash", async () => {
    api.me.addresses.mockResolvedValue([home]);
    show();
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);
    const payment = screen.getByRole("region", { name: "Payment" });
    expect(within(payment).getByText("Card, bank transfer or USSD on a secure payment page")).toBeTruthy();
    expect(within(payment).queryByRole("radio")).toBeNull();
    expect(screen.getByText("Your order is sent once we verify the payment.")).toBeTruthy();
    fireEvent.click(screen.getByRole("radio", { name: "Pickup" }));
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);
    expect(document.body.textContent).not.toMatch(/wallet|pay on delivery|cash on delivery/i);
  });

  it("lets a customer in Enugu type an address: their own areas are offered and one price is asked for", async () => {
    window.localStorage.setItem("gudmeal.area.v1", "Independence Layout");
    show();
    expect(await screen.findByText(/1 product from/)).toBeTruthy();
    expect(screen.getByText("Add your phone number")).toBeTruthy();

    fireEvent.click(await screen.findByRole("button", { name: /Add a delivery address/ }, ready));
    const area = screen.getByLabelText("Area") as HTMLSelectElement;
    await waitFor(() => expect(area.value).toBe("Independence Layout"));
    const offered = [...area.options].map((o) => o.value);
    expect(offered).toEqual(expect.arrayContaining(["Independence Layout", "Enugu GRA", "Lekki Phase 1"]));
    type("Street address", "12 Ogui Road");
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Done" }));

    inSheet(/Instructions for the rider/, () => type("Delivery instructions", "Blue gate"));
    inSheet(/Phone number/, () => type("Phone number", "08030000000"));
    expect(screen.getByRole("button", { name: /Phone number\s*08030000000/ })).toBeTruthy();
    expect(payButton().disabled).toBe(true); // nothing is paid for while the address is still being typed

    await waitFor(() => expect(api.orders.quote).toHaveBeenCalled(), ready);
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);
    // One request for the finished address and phone number, not one for each letter.
    expect(api.orders.quote).toHaveBeenCalledTimes(1);
    expect(api.orders.quote.mock.calls[0]![0].delivery_address).toEqual({
      line1: "12 Ogui Road", area: "Independence Layout", city: "Enugu", state: "Enugu", estate: null, building: null, gate: null,
      location: { lat: 6.4473, lng: 7.5214 }, instructions: "Blue gate", contact_phone: "+2348030000000",
    });
    expect(api.orders.quote.mock.calls[0]![0].scheduled_for).toBeNull();
    // The address shows on the page, with the summary and the total.
    expect(screen.getByRole("button", { name: "Edit address" })).toBeTruthy();
    expect(screen.getByText("Total to pay")).toBeTruthy();
    expect(payButton().textContent).toBe("Pay to order · ₦4,500");

    fireEvent.click(payButton());
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/o1"));
    expect(api.orders.create).toHaveBeenCalledWith("q1", expect.stringMatching(/^order-/), "web", "+2348030000000");
    expect(api.me.addAddress).toHaveBeenCalledWith(expect.objectContaining({ line1: "12 Ogui Road", contact_phone: "+2348030000000", label: "Saved at checkout" }));
  });

  it("a new address has the estate, the house and the gate: they are priced, shown, and saved with it", async () => {
    show();
    fireEvent.click(await screen.findByRole("button", { name: /Add a delivery address/ }, ready));
    const fill = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
    fill("Street address", "12 Test Street");
    fill("House, block, floor or flat (optional)", "Block C, flat 4");
    fill("Estate (optional)", " Friends Colony Estate ");
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Done" }));
    inSheet(/Phone number/, () => type("Phone number", "08030000000"));
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);
    const way = { estate: "Friends Colony Estate", building: "Block C, flat 4" };
    expect(api.orders.quote).toHaveBeenCalledTimes(1);
    expect(api.orders.quote.mock.calls[0]![0].delivery_address).toMatchObject({ line1: "12 Test Street", ...way, gate: null });
    const where = screen.getByRole("region", { name: "Delivery address" });
    expect(within(where).getByText("Block C, flat 4, 12 Test Street, Friends Colony Estate, Lekki Phase 1")).toBeTruthy();

    // The gate is added later: nothing is paid before the price for this address is there.
    fireEvent.click(screen.getByRole("button", { name: "Edit address" }));
    fill("Gate or entrance (optional)", "Gate 2");
    expect(payButton().disabled).toBe(true);
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Done" }));
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);
    expect(api.orders.quote.mock.calls.at(-1)![0].delivery_address).toMatchObject({ ...way, gate: "Gate 2" });
    expect(within(where).getByText("Gate: Gate 2")).toBeTruthy();
    fireEvent.click(payButton());
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/o1"));
    expect(api.orders.create.mock.calls[0]![0]).toBe("q2");
    expect(api.me.addAddress).toHaveBeenCalledWith(expect.objectContaining({ line1: "12 Test Street", ...way, gate: "Gate 2", label: "Saved at checkout" }));
  });

  it("saved addresses that could not be read are not \"none\": says so, and reads them again", async () => {
    api.me.addresses.mockResolvedValue([home]);
    api.me.addresses.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    show();
    const section = await screen.findByRole("region", { name: "Delivery address" });
    expect(await within(section).findByText("We couldn't load your saved addresses. We couldn't reach Yummy Chops.")).toBeTruthy();
    expect(within(section).getByRole("button", { name: /Add a delivery address/ })).toBeTruthy(); // a new one can be typed all the same
    fireEvent.click(within(section).getByRole("button", { name: "Try again" }));
    expect(await within(section).findByText("5 Admiralty Way, Lekki Phase 1")).toBeTruthy();
    expect(within(section).queryByText(/We couldn't load/)).toBeNull();
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);
  });

  it("a new address that was typed stays the one to deliver to when the saved ones come later", async () => {
    api.me.addresses.mockResolvedValue([home]);
    api.me.addresses.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    show();
    fireEvent.click(await screen.findByRole("button", { name: /Add a delivery address/ }, ready));
    type("Street address", "12 Test Street");
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Done" }));
    inSheet(/Instructions for the rider/, () => type("Delivery instructions", "Blue gate"));
    const section = () => within(screen.getByRole("region", { name: "Delivery address" }));
    fireEvent.click(section().getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(section().queryByText(/We couldn't load/)).toBeNull());
    expect(await section().findByText("12 Test Street, Lekki Phase 1")).toBeTruthy();
    expect(section().getByText("Blue gate")).toBeTruthy();
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);
    expect(api.orders.quote.mock.calls.at(-1)![0].delivery_address).toMatchObject({ line1: "12 Test Street", instructions: "Blue gate" });
    // The saved ones can be chosen now.
    fireEvent.click(screen.getByRole("button", { name: "Edit address" }));
    expect(screen.getByRole("radio", { name: /New address/ }).getAttribute("aria-checked")).toBe("true");
    fireEvent.click(screen.getByRole("radio", { name: /Home/ }));
    expect(section().getByText("5 Admiralty Way, Lekki Phase 1")).toBeTruthy();
  });

  it("so does a place that was found and still needs its street", async () => {
    api.me.addresses.mockResolvedValue([home]);
    api.me.addresses.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    api.places.suggestions.mockResolvedValueOnce({ suggestions: [{ place_id: "p2", title: "Test Market", subtitle: "Yaba" }] } as never);
    api.places.details.mockResolvedValueOnce({
      place: { place_id: "p2", formatted_address: "Test Market, Yaba", area: "Yaba", city: "lagos", location: { lat: 6.51, lng: 3.38 }, precision: "area" }, serviceable: true,
    });
    show();
    fireEvent.click(await screen.findByRole("button", { name: /Add a delivery address/ }, ready));
    const sheet = within(screen.getByRole("dialog"));
    fireEvent.change(sheet.getAllByRole("combobox")[0]!, { target: { value: "Test Mar" } }); // the search
    fireEvent.mouseDown(await sheet.findByRole("option", { name: /Test Market/ }, ready));
    expect(await sheet.findByText("Add your street and house number so the rider can find you.", undefined, ready)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect((await sheet.findByRole("radio", { name: /New address/ }, ready)).getAttribute("aria-checked")).toBe("true");
    expect(sheet.getByText("Add your street and house number so the rider can find you.")).toBeTruthy();
  });

  it("shows a saved address in full, wherever it can be chosen or checked", async () => {
    browserLocation("granted");
    api.me.addresses.mockResolvedValue([
      { ...home, estate: "Test Estate", building: "House 7", gate: "Second gate" }, { ...home, id: "a2", label: null, line1: "9 Other Street", area: "Yaba" },
    ]);
    show();
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);
    const line = "House 7, 5 Admiralty Way, Test Estate, Lekki Phase 1";
    expect(within(screen.getByRole("region", { name: "Delivery address" })).getByText(line)).toBeTruthy();
    expect(api.orders.quote.mock.calls[0]![0].delivery_address).toMatchObject({ estate: "Test Estate", building: "House 7", gate: "Second gate" });

    fireEvent.click(payButton());
    const far = within(screen.getByRole("dialog", { name: "Far from current location" }));
    expect(far.getByText(line)).toBeTruthy();
    expect(far.getByText("Gate: Second gate")).toBeTruthy();
    fireEvent.click(far.getByRole("button", { name: "Edit address" }));
    const choices = within(screen.getByRole("radiogroup", { name: "Saved addresses" })).getAllByRole("radio");
    expect(choices.map((c) => c.textContent)).toEqual([`Home${line}Gate: Second gate`, "9 Other Street, Yaba", "New addressSearch or use your location"]);
    expect(screen.getByRole("link", { name: "Change or remove saved addresses" }).getAttribute("href")).toBe("/account#addresses");
  });

  it("delivery needs a phone number: Pay waits for it, then it goes with the order and the quote and is remembered", async () => {
    api.me.addresses.mockResolvedValue([{ ...home, estate: "Test Estate", building: "House 7", gate: "Second gate", contact_phone: null }]);
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
    const invalidate = vi.spyOn(qc, "invalidateQueries");
    show(qc);
    await waitFor(() => expect(api.orders.quote).toHaveBeenCalled(), ready);
    expect(await screen.findByText("Total to pay")).toBeTruthy();
    expect(screen.getByTestId("phone-problem").textContent).toBe("Add a phone number so the rider can call you");
    expect(payButton().disabled).toBe(true);

    // Not a Nigerian number: still waiting.
    inSheet(/Phone number/, () => type("Phone number", "12345"));
    expect(screen.getByTestId("phone-problem").textContent).toMatch(/Enter a Nigerian phone number/);
    expect(payButton().disabled).toBe(true);

    // The tip under the total opens the same sheet.
    fireEvent.click(screen.getByRole("button", { name: /Enter a Nigerian phone number/ }));
    fireEvent.change(screen.getByLabelText("Phone number"), { target: { value: "0803 123 4567" } });
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Save" }));
    expect(screen.queryByTestId("phone-problem")).toBeNull();
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);
    expect(api.orders.quote.mock.calls.at(-1)![0].delivery_address).toEqual(expect.objectContaining({ id: "a1", contact_phone: "+2348031234567" }));

    fireEvent.click(payButton());
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/o1"));
    expect(api.orders.create).toHaveBeenCalledWith(expect.any(String), expect.any(String), "web", "+2348031234567");
    // The Orders list is read again, and the number fills in the next checkout.
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["orders"] });
    expect(window.localStorage.getItem("gudmeal.contact-phone.v1")).toBe("+2348031234567");
    // The whole address is saved again, so nothing of it may be missing.
    const { id: _id, ...rest } = home;
    await waitFor(() => expect(api.me.updateAddress.mock.calls).toEqual([
      ["a1", { ...rest, estate: "Test Estate", building: "House 7", gate: "Second gate", contact_phone: "+2348031234567" }],
    ]));
  });

  it("an empty cart leads to the shops, and offers no medicines while pharmacies wait for their licence", async () => {
    saveCart([]);
    show();
    expect(await screen.findByText("Your cart is empty", undefined, ready)).toBeTruthy();
    expect(screen.getByRole("link", { name: "Browse shops" }).getAttribute("href")).toBe("/restaurants");
    expect(document.body.textContent).not.toMatch(/pharmac|medicine/i);
  });

  it("with nothing in the cart, an order that is not paid yet can be paid for", async () => {
    saveCart([]);
    api.orders.list.mockResolvedValueOnce([{ id: "o9", short_code: "AB12CD", restaurant_name: "Mama Put", status: "pending_payment", actions: { pay: true } }]);
    show();
    expect(await screen.findByText("Order #AB12CD from Mama Put is not paid yet.", undefined, ready)).toBeTruthy();
    expect(screen.getByRole("link", { name: /Pay for it/ }).getAttribute("href")).toBe("/orders/o9");
    expect(screen.getByText("Your cart is empty")).toBeTruthy();
  });

  it("an order that was made just now is not called unpaid while the payment page opens, only when they come back without paying", async () => {
    api.me.addresses.mockResolvedValue([home]);
    api.orders.list.mockResolvedValue([{ id: "o1", short_code: "AB12CD", restaurant_name: "Ofada Hub", status: "pending_payment", actions: { pay: true } }]);
    show();
    await canPay();
    fireEvent.click(payButton());
    expect(await screen.findByText("Opening the payment page…", undefined, ready)).toBeTruthy();
    expect(goTo).toHaveBeenCalledWith("https://checkout.test/o1");
    expect(screen.getByRole("link", { name: "Go to my orders" }).getAttribute("href")).toBe("/orders");
    expect(screen.queryByText("Your cart is empty")).toBeNull();
    expect(api.orders.list).not.toHaveBeenCalled();
    fireEvent(window, new Event("pageshow")); // the browser kept the page, and shows it again
    expect(await screen.findByText("Order #AB12CD from Ofada Hub is not paid yet.", undefined, ready)).toBeTruthy();
    expect(screen.queryByText("Opening the payment page…")).toBeNull();
  });

  describe("what was typed here before they went to the cart, to a shop or to the payment page", () => {
    const chooseArea = (name: string, lat: number, lng: number) =>
      window.localStorage.setItem("gudmeal.area.v2", JSON.stringify({ name, city: "lagos", lat, lng }));

    it("is there when they come back: the order goes to that address, never to a saved one or to the area they looked at since", async () => {
      api.me.addresses.mockResolvedValue([home]);
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
      const page = show(qc);
      await canPay();
      fireEvent.click(screen.getByRole("button", { name: "Edit address" }));
      fireEvent.click(screen.getByRole("radio", { name: /New address/ }));
      type("Street address", "12 Ogui Road");
      fireEvent.change(screen.getByLabelText("Estate (optional)"), { target: { value: "Test Estate" } });
      fireEvent.click(sheet().getByRole("button", { name: "Done" }));
      inSheet(/Instructions for the rider/, () => type("Delivery instructions", "Blue gate"));
      inSheet(/Phone number/, () => type("Phone number", "08031234567"));
      expect(screen.queryByText(/the area you chose/)).toBeNull();
      page.unmount();

      chooseArea("Victoria Island", 6.4281, 3.4219);
      api.orders.quote.mockClear();
      show(qc);
      await canPay();
      expect(api.orders.quote.mock.calls.map(([req]) => req.delivery_address)).toEqual([{
        line1: "12 Ogui Road", area: "Lekki Phase 1", city: "Lagos", state: "Lagos", location: { lat: 6.4478, lng: 3.4723 },
        estate: "Test Estate", building: null, gate: null, instructions: "Blue gate", contact_phone: "+2348031234567",
      }]);
      const where = region("Delivery address");
      expect(where.getByText("12 Ogui Road, Test Estate, Lekki Phase 1")).toBeTruthy();
      expect(where.getByText("This address is not in Victoria Island, the area you chose. Price and time are for this address.")).toBeTruthy();
      cleanup();

      me.uid = "u2"; // somebody else in this browser
      show();
      await canPay();
      expect(api.orders.quote.mock.calls.at(-1)![0].delivery_address).toMatchObject({ id: "a1", contact_phone: "+2348030000000" });
    });

    it("also the instructions for a saved address, pickup and the time", async () => {
      api.me.addresses.mockResolvedValue([{ ...home, instructions: "Blue gate" }]);
      const page = show();
      await canPay();
      inSheet(/Instructions for the rider/, () => type("Delivery instructions", "Red gate"));
      fireEvent.click(screen.getByRole("radio", { name: "Pickup" }));
      fireEvent.click(screen.getByRole("button", { name: /^Standard/ }));
      fireEvent.click(screen.getByRole("radio", { name: /^Schedule/ }));
      const at = screen.getByLabelText<HTMLInputElement>("Date and time").value;
      page.unmount();

      show();
      expect((await screen.findByLabelText<HTMLInputElement>("Date and time", undefined, ready)).value).toBe(at);
      expect(screen.getByRole("radio", { name: "Pickup" }).getAttribute("aria-checked")).toBe("true");
      fireEvent.click(screen.getByRole("radio", { name: "Delivery" }));
      expect(await screen.findByRole("button", { name: /Instructions for the rider\s*Red gate/ })).toBeTruthy();
      await canPay();
      expect(api.orders.quote.mock.calls.at(-1)![0]).toMatchObject({ delivery_address: { id: "a1", instructions: "Red gate" }, scheduled_for: expect.any(String) });
    });

    it("the address that the page took by itself is not kept: it is one in the area they chose", async () => {
      const work = { ...home, id: "a2", label: "Work", line1: "1 Herbert Macaulay Way", area: "Yaba", location: { lat: 6.5095, lng: 3.3711 } };
      api.me.addresses.mockResolvedValue([home, work]);
      const page = show();
      await canPay();
      expect(region("Delivery address").getByText("5 Admiralty Way, Lekki Phase 1")).toBeTruthy();
      page.unmount();
      chooseArea("Yaba", 6.5095, 3.3711);
      const back = show();
      await canPay();
      expect(region("Delivery address").getByText("1 Herbert Macaulay Way, Yaba")).toBeTruthy();
      // One that they choose is.
      fireEvent.click(screen.getByRole("button", { name: "Edit address" }));
      fireEvent.click(screen.getByRole("radio", { name: /Home/ }));
      expect(screen.queryByText(/This address is not in Yaba/)).toBeNull(); // they know where it is
      back.unmount();
      chooseArea("Ikoyi", 6.452, 3.435);
      show();
      await canPay();
      expect(api.orders.quote.mock.calls.at(-1)![0].delivery_address).toMatchObject({ id: "a1" });
      expect(screen.getByText(/This address is not in Ikoyi, the area you chose/)).toBeTruthy();
    });

    it("directions lead to one door: they stay with their address, and never go along to another one", async () => {
      const work = { ...home, id: "a2", label: "Work", line1: "1 Herbert Macaulay Way", area: "Yaba", location: { lat: 6.5095, lng: 3.3711 }, instructions: "Third floor" };
      api.me.addresses.mockResolvedValue([home, work]);
      const sentTo = () => api.orders.quote.mock.calls.at(-1)![0].delivery_address;
      const page = show();
      await canPay();
      inSheet(/Instructions for the rider/, () => type("Delivery instructions", "Gate code 1234"));
      page.unmount();
      chooseArea("Yaba", 6.5095, 3.3711); // whoever writes how to get to a door means that door
      const again = show();
      await canPay();
      expect(sentTo()).toMatchObject({ id: "a1", instructions: "Gate code 1234" });
      expect(screen.getByText(/This address is not in Yaba, the area you chose/)).toBeTruthy();
      again.unmount();
      api.me.addresses.mockResolvedValue([work]); // they have removed the other one since
      show();
      await canPay();
      expect(sentTo()).toMatchObject({ id: "a2", instructions: "Third floor" });
    });

    it("whoever has said since where things go is asked nothing: the order goes there, and the rest is still filled in", async () => {
      const page = show();
      expect(await screen.findByText(/1 product from/)).toBeTruthy();
      fireEvent.click(await screen.findByRole("button", { name: /Add a delivery address/ }, ready));
      type("Street address", "12 Ogui Road");
      fireEvent.click(sheet().getByRole("button", { name: "Done" }));
      inSheet(/Phone number/, () => type("Phone number", "08031234567"));
      page.unmount();
      api.me.addresses.mockResolvedValue([home]); // the answer to "Where should we deliver?"
      forgetTypedAddress();
      show();
      await canPay();
      expect(api.orders.quote.mock.calls.at(-1)![0].delivery_address).toMatchObject({ id: "a1", contact_phone: "+2348031234567" });
      expect(document.body.textContent).not.toContain("12 Ogui Road");
    });
  });

  describe("a street that was typed into the search, where nothing was picked", () => {
    const search = (text: string) => fireEvent.change(sheet().getByRole("combobox", { name: "Find your address" }), { target: { value: text } });
    const done = () => fireEvent.click(sheet().getByRole("button", { name: "Done" }));
    const open = async () => fireEvent.click(await screen.findByRole("button", { name: /Add a delivery address/ }, ready));

    it("is the street, in the area they chose, also when they only close the sheet", async () => {
      window.localStorage.setItem("gudmeal.area.v1", "Victoria Island");
      show();
      await open();
      search("12 Adeola Odeku Street");
      done();
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(await screen.findByText("12 Adeola Odeku Street, Victoria Island", undefined, ready)).toBeTruthy();
      cleanup();
      window.sessionStorage.clear();

      show();
      await open();
      search("5 Akin Adesola Street");
      fireEvent.keyDown(window, { key: "Escape" });
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(await screen.findByText("5 Akin Adesola Street, Victoria Island", undefined, ready)).toBeTruthy();
    });

    it("asks for its area once when nobody has said where they are", async () => {
      show();
      await open();
      search("12 Adeola Odeku Street");
      done();
      expect(sheet().getByRole("alert").textContent).toBe("Is this street in Lekki Phase 1? If not, choose its area.");
      expect(document.activeElement).toBe(screen.getByLabelText("Area"));
      fireEvent.change(screen.getByLabelText("Area"), { target: { value: "Victoria Island" } });
      done();
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(await screen.findByText("12 Adeola Odeku Street, Victoria Island", undefined, ready)).toBeTruthy();
    });

    it("the sheet does not close without a word when the street is too short, or when the search has another one", async () => {
      show();
      await open();
      type("Street address", "12");
      done();
      expect(sheet().getByRole("alert").textContent).toBe("Add your street and house number so the rider can find you.");
      type("Street address", "12 Ogui Road");
      expect(sheet().queryByRole("alert")).toBeNull();
      done();
      expect(await screen.findByText("12 Ogui Road, Lekki Phase 1", undefined, ready)).toBeTruthy();

      fireEvent.click(screen.getByRole("button", { name: "Edit address" }));
      search("5 Bourdillon Road");
      fireEvent.keyDown(window, { key: "Escape" });
      expect(sheet().getByRole("alert").textContent).toMatch(/^You typed “5 Bourdillon Road” in the search\. If the rider should go there, write it here\./);
      done();
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(screen.getByText("12 Ogui Road, Lekki Phase 1")).toBeTruthy();
    });
  });

  describe("why nobody can pay yet stands beside the button", () => {
    it("no address, then no phone number: each opens its own sheet", async () => {
      show();
      fireEvent.click(await screen.findByRole("button", { name: "Choose a delivery address to go on." }, ready));
      expect(document.getElementById(payButton().getAttribute("aria-describedby")!)!.textContent).toBe("Choose a delivery address to go on.");
      type("Street address", "12 Ogui Road");
      fireEvent.click(sheet().getByRole("button", { name: "Done" }));
      fireEvent.click(await bar().findByRole("button", { name: "Add a phone number so the rider can call you" }, ready));
      type("Phone number", "08030000000");
      fireEvent.click(sheet().getByRole("button", { name: "Save" }));
      await canPay();
      expect(payButton().getAttribute("aria-describedby")).toBeNull();
      expect(payButton().parentElement!.textContent).toBe("Pay to order · ₦4,500");
    });

    it("a clear no is the server's sentence, and asking again would not help; without a connection it may", async () => {
      api.me.addresses.mockResolvedValue([home]);
      api.orders.quote.mockRejectedValue(new ApiError(409, "out_of_delivery_area", "Ofada Hub does not deliver to this address."));
      show();
      expect(await bar().findByText("Ofada Hub does not deliver to this address.", undefined, ready)).toBeTruthy();
      expect(region("Summary").getByText("This order can't go through yet")).toBeTruthy();
      expect(region("Summary").getByText("Ofada Hub does not deliver to this address.")).toBeTruthy();
      expect(screen.queryByText("Something went wrong")).toBeNull();
      expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
      cleanup();

      api.orders.quote.mockImplementation(async (req) => quoteFor(req));
      api.orders.quote.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
      show();
      fireEvent.click(await screen.findByRole("button", { name: "Try again" }, ready));
      await canPay();
    });
  });

  describe("delivery or pickup", () => {
    const way = (name: string) => screen.getByRole<HTMLButtonElement>("radio", { name });

    it("only what the shop has can be chosen, and why is written there", async () => {
      api.catalog.restaurant.mockImplementation(async (id) => shopWith({ id, supports_pickup: false }));
      api.me.addresses.mockResolvedValue([home]);
      show();
      expect(await screen.findByText("Ofada Hub does not offer pickup", undefined, ready)).toBeTruthy();
      expect([way("Delivery").disabled, way("Pickup").disabled]).toEqual([false, true]);
      expect(way("Delivery").getAttribute("aria-checked")).toBe("true");
      await waitFor(() => expect(payButton().disabled).toBe(false), ready);
      // When it arrives is the server's own time, with no later end that nobody knows of.
      expect(screen.getByText("About 30 min")).toBeTruthy();
    });

    it("a shop without delivery is priced for pickup straight away, and nobody is asked for an address", async () => {
      api.catalog.restaurant.mockImplementation(async (id) => shopWith({ id, supports_delivery: false }));
      show();
      expect(await screen.findByText("Ofada Hub does not offer delivery", undefined, ready)).toBeTruthy();
      expect(way("Pickup").getAttribute("aria-checked")).toBe("true");
      expect(screen.queryByRole("region", { name: "Delivery address" })).toBeNull();
      await waitFor(() => expect(payButton().disabled).toBe(false), ready);
      expect(api.orders.quote.mock.calls.map(([req]) => [req.fulfillment, req.delivery_address])).toEqual([["pickup", null]]);
    });

    it("for pickup it says where to collect it, and offers nobody free delivery", async () => {
      const shop = { address: "3 Market Road, Yaba", location: { lat: 6.51, lng: 3.38 } };
      api.catalog.restaurant.mockImplementation(async (id) => ({ ...shopWith({ id }), ...shop }));
      api.me.addresses.mockResolvedValue([home]);
      show();
      await canPay();
      expect(screen.getByText("Free delivery with Yummy Chops Plus.")).toBeTruthy();
      expect(screen.queryByRole("region", { name: "Where to collect it" })).toBeNull();
      fireEvent.click(way("Pickup"));
      const where = region("Where to collect it");
      expect(where.getByText("Ofada Hub")).toBeTruthy();
      expect(where.getByText("3 Market Road, Yaba")).toBeTruthy();
      expect(where.getByRole("link", { name: "Show it on the map: Ofada Hub" }).getAttribute("href")).toBe(directionsUrl(shop.location));
      expect(screen.queryByText("Free delivery with Yummy Chops Plus.")).toBeNull();
    });

    it("both can be chosen as long as the shop could not be read: the server decides", async () => {
      api.catalog.restaurant.mockRejectedValue(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
      show();
      await screen.findByText(/1 product from/, undefined, ready);
      await waitFor(() => expect(api.catalog.restaurant).toHaveBeenCalledWith("r1"));
      expect([way("Delivery").disabled, way("Pickup").disabled]).toEqual([false, false]);
      expect(screen.queryByText(/does not offer|couldn't reach/)).toBeNull();
    });
  });

  it("a voucher that is refused is never folded away with its reason, and the order can go on without it", async () => {
    api.me.addresses.mockResolvedValue([home]);
    api.orders.quote.mockImplementation(async (req) => {
      if (req.voucher_code) throw new ApiError(422, "voucher_invalid", "This voucher has expired");
      return quoteFor(req);
    });
    show();
    const promo = await screen.findByRole("button", { name: /Got a promo code/ }, ready);
    fireEvent.click(promo);
    fireEvent.change(screen.getByLabelText("Voucher code"), { target: { value: "old1" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    fireEvent.click(promo); // folded away before the server has answered
    expect((await region("Payment").findByText("This voucher has expired", undefined, ready)).getAttribute("role")).toBe("alert");
    expect(bar().getByText("This voucher has expired")).toBeTruthy(); // that is why nobody can pay now
    expect(region("Summary").queryByText("This voucher has expired")).toBeNull();
    expect(promo.getAttribute("aria-expanded")).toBe("true");
    expect(payButton().disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Continue without it" }));
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);
    expect(screen.queryByText("This voucher has expired")).toBeNull();
    expect(api.orders.quote.mock.calls.at(-1)![0].voucher_code).toBeNull();
  });

  it("a voucher that is refused only when the order is made has the same way on, beside the Pay button", async () => {
    api.me.addresses.mockResolvedValue([home]);
    api.orders.quote.mockImplementation(async (req) => {
      const quote = quoteFor(req);
      return req.voucher_code ? { ...quote, breakdown: { ...quote.breakdown, voucher_code: req.voucher_code } } : quote;
    });
    api.orders.create.mockRejectedValueOnce(new ApiError(422, "voucher_invalid", "This voucher was used with this phone number already. Take it off to go on."));
    show();
    fireEvent.click(await screen.findByRole("button", { name: /Got a promo code/ }, ready));
    fireEvent.change(screen.getByLabelText("Voucher code"), { target: { value: "hello" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await screen.findByText("Voucher HELLO applied.", undefined, ready);
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);
    fireEvent.click(payButton());
    expect(await screen.findByText(/used with this phone number already/, undefined, ready)).toBeTruthy();
    expect(screen.queryByText("Voucher HELLO applied.")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Continue without it" }));
    await waitFor(() => expect(api.orders.quote.mock.calls.at(-1)![0].voucher_code).toBeNull(), ready);
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);
    expect(screen.queryByText(/used with this phone number already/)).toBeNull();
    expect(screen.getByLabelText<HTMLInputElement>("Voucher code").value).toBe("");
  });

  const voucher = (code: string, value_kobo: number, min_subtotal_kobo: number) =>
    ({ code, description: "", value_kobo, min_subtotal_kobo, ends_at: null, source: "points" });
  /** The server takes every code but this one, which it knows as a friend's. */
  const withCodes = async (req: QuoteRequest) => {
    if (req.voucher_code === "ADA-7KQ2") {
      throw new ApiError(422, "voucher_invalid", "This is a friend's invitation code, for new customers.", { invitation: "ADA-7KQ2" });
    }
    const quote = quoteFor(req);
    return { ...quote, breakdown: { ...quote.breakdown, voucher_code: req.voucher_code ?? null } };
  };

  it("their own vouchers are there without opening anything: one press, or what is still missing for them", async () => {
    api.me.addresses.mockResolvedValue([home]);
    api.orders.quote.mockImplementation(withCodes);
    api.rewards.vouchers.mockResolvedValueOnce([voucher("YC-BIG", 200_000, 500_000), voucher("YC-ONE", 100_000, 300_000), voucher("YC-TWO", 50_000, 600_000)]);
    show();
    await canPay();
    const lines = () => within(screen.getByRole("list", { name: "Your vouchers" })).getAllByRole("listitem").map((l) => l.textContent);
    await waitFor(() => expect(lines()).toEqual(["₦1,000 off · orders from ₦3,000Use it: ₦1,000 off", "Add ₦1,500 more to use your ₦2,000 off."]));
    expect(screen.queryByRole("group", { name: "More of your vouchers" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /^Use it/ }));
    await waitFor(() => expect(api.orders.quote.mock.calls.at(-1)![0].voucher_code).toBe("YC-ONE"), ready);
    await canPay();
    expect(lines()[0]).toBe("₦1,000 off this orderTake it off: ₦1,000 off");
    fireEvent.click(screen.getByRole("button", { name: /Got a promo code\?/ }));
    expect(within(screen.getByRole("group", { name: "More of your vouchers" })).getByRole("button").textContent).toBe("₦500 off · YC-TWO");
    fireEvent.click(screen.getByRole("button", { name: /^Take it off/ }));
    await waitFor(() => expect(api.orders.quote.mock.calls.at(-1)![0].voucher_code).toBeNull(), ready);
  });

  describe("a friend's invitation code in the field for promo codes", () => {
    const payment = () => region("Payment");
    async function apply() {
      show();
      await canPay();
      fireEvent.click(screen.getByRole("button", { name: /Got a promo code\?/ }));
      fireEvent.change(screen.getByLabelText("Voucher code"), { target: { value: "ada-7kq2" } });
      fireEvent.click(screen.getByRole("button", { name: "Apply" }));
      await waitFor(() => expect(api.rewards.applyReferral.mock.calls).toEqual([["ADA-7KQ2"]]), ready);
    }
    beforeEach(() => {
      api.me.addresses.mockResolvedValue([home]);
      api.orders.quote.mockImplementation(withCodes);
    });

    it("brings the voucher for it straight away", async () => {
      api.rewards.applyReferral.mockResolvedValueOnce({ applied: true, voucher: voucher("YCR-ABC234", 100_000, 300_000) });
      await apply();
      expect((await payment().findByText("₦1,000 off from your friend's invitation", undefined, ready)).getAttribute("role")).toBe("status");
      await waitFor(() => expect(api.orders.quote.mock.calls.at(-1)![0].voucher_code).toBe("YCR-ABC234"), ready);
      await canPay();
      expect(screen.queryByText(/This is a friend's invitation code/)).toBeNull();
      expect(api.rewards.applyReferral).toHaveBeenCalledTimes(1);
    });

    it("a voucher that this cart is too small for is not used: it says what is missing", async () => {
      api.rewards.applyReferral.mockResolvedValueOnce({ applied: true, voucher: voucher("YCR-ABC234", 100_000, 500_000) });
      await apply();
      expect(await payment().findByText("₦1,000 off from your friend's invitation. Add ₦1,500 more to use it.", undefined, ready)).toBeTruthy();
      await canPay();
      expect(api.orders.quote.mock.calls.at(-1)![0].voucher_code).toBeNull();
    });

    it("that they can't use: the server's words, and the order goes on without it", async () => {
      const text = "Referral codes are for new customers, before their first order";
      api.rewards.applyReferral.mockRejectedValueOnce(new ApiError(422, "validation_failed", text));
      await apply();
      expect((await payment().findByText(text, undefined, ready)).getAttribute("role")).toBe("alert");
      fireEvent.click(screen.getByRole("button", { name: "Continue without it" }));
      await canPay();
      expect(screen.queryByText(text)).toBeNull();
      expect(api.orders.quote.mock.calls.at(-1)![0].voucher_code).toBeNull();
    });

    it("is noted when there is no gift for it now", async () => {
      await apply();
      expect(await payment().findByText("Your friend's invitation is noted. There is no discount for it now.", undefined, ready)).toBeTruthy();
      await canPay();
      expect(api.orders.quote.mock.calls.at(-1)![0].voucher_code).toBeNull();
    });
  });

  describe("if something is sold out", () => {
    const withChoice = async (req: QuoteRequest) => ({ ...quoteFor(req), if_unavailable: req.if_unavailable ?? ("remove" as const) });
    const choice = (name: string) => screen.getByRole<HTMLInputElement>("radio", { name });
    afterEach(() => { api.orders.quote.mockImplementation(async (req) => quoteFor(req)); });

    it("shows what the customer chose the last time, as the price says it; another choice asks for a new price", async () => {
      saveCart([line("r1", "Ofada Hub", "ofada", "Ofada rice"), line("p1", "MedPlus", "para", "Paracetamol")]);
      api.me.addresses.mockResolvedValue([home]);
      api.orders.quote.mockImplementation(withChoice);
      show();
      await waitFor(() => expect(payButton().disabled).toBe(false), ready);
      expect(api.orders.quote.mock.calls.map(([r]) => r.if_unavailable)).toEqual([null, null]); // the server knows it
      const group = screen.getByRole("group", { name: "If something is sold out" });
      expect(within(group).getAllByRole("radio")).toHaveLength(3);
      expect(choice("Take it off and refund me").checked).toBe(true);
      expect(within(group).getByText("We message you. If you don't answer in time, we take it off and refund it.")).toBeTruthy();

      let answer = () => {};
      const held = new Promise<void>((done) => { answer = done; });
      api.orders.quote.mockImplementation(async (req) => { await held; return withChoice(req); });
      fireEvent.click(choice("Cancel the whole order"));
      expect(choice("Cancel the whole order").checked).toBe(true);
      expect(payButton().disabled).toBe(true); // nothing is ordered on the price with the other choice
      answer();
      await waitFor(() => expect(payButton().disabled).toBe(false), ready);
      expect(payButton().textContent).toBe("Pay to order · ₦9,000");
      expect(api.orders.quote.mock.calls.slice(2).map(([r]) => [r.restaurant_id, r.if_unavailable])).toEqual([["r1", "cancel"], ["p1", "cancel"]]);
      fireEvent.click(payButton());
      await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/cart"));
      expect(api.orders.create.mock.calls.map((c) => c[0])).toEqual(["q3", "q4"]);
    });

    it("stays where it is while something else is changed", async () => {
      api.me.addresses.mockResolvedValue([home]);
      api.orders.quote.mockImplementation(withChoice);
      show();
      await waitFor(() => expect(payButton().disabled).toBe(false), ready);
      api.orders.quote.mockImplementation(() => new Promise(() => {}));
      fireEvent.click(screen.getByRole("radio", { name: "Pickup" }));
      await waitFor(() => expect(api.orders.quote).toHaveBeenCalledTimes(2), ready);
      expect(choice("Take it off and refund me").checked).toBe(true);
      expect(api.orders.quote.mock.calls[1]![0].if_unavailable).toBeNull(); // it was not chosen here
    });

    it("is not asked when the server does not know it", async () => {
      api.me.addresses.mockResolvedValue([home]);
      show();
      await waitFor(() => expect(payButton().disabled).toBe(false), ready);
      expect(screen.queryByText("If something is sold out")).toBeNull();
    });
  });

  describe("something is sold out before it is paid", () => {
    const stew = { ...line("r1", "Ofada Hub", "stew", "Beef stew", 5), selections: [{ group_id: "g", choice_ids: ["hot"] }] as never[] };
    const saved = () => (JSON.parse(window.localStorage.getItem("gudmeal.cart.v2")!) as { items: object[] }).items;
    beforeEach(() => {
      saveCart([line("r1", "Ofada Hub", "ofada", "Ofada rice"), stew, line("p1", "MedPlus", "para", "Paracetamol")]);
      api.me.addresses.mockResolvedValue([home]);
    });
    afterEach(() => { api.orders.quote.mockImplementation(async (req) => quoteFor(req)); });

    it("while the price is asked: the server's words, and back to the cart, where it is marked", async () => {
      const error = new ApiError(409, "item_unavailable", "Only 3 left of Beef stew", { item_id: "stew", left: 3 });
      api.orders.quote.mockImplementation(async (req) => { if (req.restaurant_id === "r1") throw error; return quoteFor(req); });
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      const invalidate = vi.spyOn(qc, "invalidateQueries");
      show(qc);
      expect(await region("Summary").findByText("Only 3 left of Beef stew", undefined, ready)).toBeTruthy();
      expect(payButton().disabled).toBe(true);
      expect(screen.queryByRole("button", { name: "Try again" })).toBeNull(); // asking again does not bring it back
      fireEvent.click(screen.getByRole("button", { name: "Back to the cart" }));
      expect(push).toHaveBeenCalledWith("/cart");
      expect(notice()).toEqual({ text: "Only 3 left of Beef stew", keys: [stew.key] });
      expect(invalidate).toHaveBeenCalledWith({ queryKey: ["restaurant", "r1"] }); // the cart must not mark by an old menu
      expect(invalidate).not.toHaveBeenCalledWith({ queryKey: ["restaurant", "p1"] });
    });

    it("an option that is gone marks the things that were chosen with it", async () => {
      const error = new ApiError(409, "item_unavailable", "Hot is unavailable", { choice_id: "hot" });
      api.orders.quote.mockImplementation(async (req) => { if (req.restaurant_id === "r1") throw error; return quoteFor(req); });
      show();
      fireEvent.click(await screen.findByRole("button", { name: "Back to the cart" }, ready));
      expect(notice()).toEqual({ text: "Hot is unavailable", keys: [stew.key] });
    });

    it("so does an option that the shop took off its menu, and one that has to be chosen now", async () => {
      for (const details of [{ choice_id: "hot" }, { group_id: "g", item_id: "stew" }]) {
        const error = new ApiError(422, "validation_failed", "Unknown option choice", details);
        api.orders.quote.mockImplementation(async (req) => { if (req.restaurant_id === "r1") throw error; return quoteFor(req); });
        show();
        fireEvent.click(await screen.findByRole("button", { name: "Back to the cart" }, ready));
        expect(notice()!.keys).toEqual([stew.key]);
        expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
        cleanup();
      }
    });

    it("while paying: what the server names is marked, and the cart is still there", async () => {
      const text = "Beef stew is sold out at Ofada Hub now. Please order again without it.";
      show();
      await waitFor(() => expect(payButton().disabled).toBe(false), ready);
      api.orders.checkoutMany.mockRejectedValueOnce(new ApiError(409, "no_longer_available", text, { items: ["Beef stew"] }));
      fireEvent.click(payButton());
      expect(await screen.findByText(text)).toBeTruthy();
      expect(goTo).not.toHaveBeenCalled();
      expect(saved()).toHaveLength(3);
      fireEvent.click(screen.getByRole("button", { name: "Back to the cart" }));
      expect(notice()).toEqual({ text, keys: [stew.key] });
      expect(push).toHaveBeenCalledWith("/cart");
    });

    it("a shop that takes no orders now: everything from it is marked", async () => {
      const text = "Ofada Hub is not taking orders right now.";
      show();
      await waitFor(() => expect(payButton().disabled).toBe(false), ready);
      api.orders.checkoutMany.mockRejectedValueOnce(new ApiError(409, "no_longer_available", text, { items: [] }));
      fireEvent.click(payButton());
      fireEvent.click(await screen.findByRole("button", { name: "Back to the cart" }));
      expect(notice()).toEqual({ text, keys: ["r1/ofada##", stew.key] });
    });

    it("a blocked account hears why, and can write to our team", async () => {
      const text = "Your account can't place orders right now. Please write to us under Help, or to customercare@yummy247.com.";
      show();
      await waitFor(() => expect(payButton().disabled).toBe(false), ready);
      api.orders.create.mockRejectedValueOnce(new ApiError(403, "account_blocked", text));
      fireEvent.click(payButton());
      expect(await screen.findByText(text)).toBeTruthy();
      expect(screen.getByRole("link", { name: "Write to Support" }).getAttribute("href")).toBe("/support");
      expect(screen.queryByRole("button", { name: "Back to the cart" })).toBeNull();
    });
  });

  it("two quick presses of Pay order and pay once", async () => {
    api.me.addresses.mockResolvedValue([home]);
    show();
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);
    const button = payButton();
    act(() => { button.click(); button.click(); });
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/o1"));
    expect(api.orders.create).toHaveBeenCalledTimes(1);
    expect(api.orders.checkout).toHaveBeenCalledTimes(1);
  });

  it("has a row for each fee, also for a small order", async () => {
    api.me.addresses.mockResolvedValue([home]);
    const rows = () => [...screen.getByRole("region", { name: "Summary" }).querySelectorAll("dl > div")].map((d) => d.textContent);
    show();
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);
    expect(rows()).toEqual(["Products₦3,500", "Delivery₦800", "Service fee₦200", "VAT on fees₦0"]);
    cleanup();

    api.orders.quote.mockImplementationOnce(async (req) => {
      const q = quoteFor(req);
      return { ...q, breakdown: { ...q.breakdown, small_order_fee_kobo: 30_000, total_kobo: 480_000 } };
    });
    show();
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);
    expect(rows()).toEqual(["Products₦3,500", "Delivery₦800", "Service fee₦200", "Small order fee₦300", "VAT on fees₦0"]);
    expect(payButton().textContent).toBe("Pay to order · ₦4,800");
  });

  it("says until which amount a small order costs a fee, when the server says it", async () => {
    api.me.addresses.mockResolvedValue([home]);
    api.catalog.publicConfig.mockResolvedValueOnce({ small_order_threshold_kobo: 300_000 });
    api.orders.quote.mockImplementationOnce(async (req) => {
      const q = quoteFor(req);
      return { ...q, breakdown: { ...q.breakdown, small_order_fee_kobo: 30_000 } };
    });
    show();
    expect(await screen.findByText("Small order fee (orders under ₦3,000)", undefined, ready)).toBeTruthy();
  });

  it("asks for one price as the page opens with a saved address, its phone number and instructions filled in", async () => {
    api.me.addresses.mockResolvedValue([{ ...home, instructions: "Blue gate" }]);
    show();
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);
    expect(api.orders.quote).toHaveBeenCalledTimes(1);
    expect(api.orders.quote.mock.calls[0]![0].delivery_address).toEqual(expect.objectContaining({
      id: "a1", instructions: "Blue gate", contact_phone: "+2348030000000",
    }));
  });

  it("fills the phone number in from this browser or the saved address", async () => {
    window.localStorage.setItem("gudmeal.contact-phone.v1", "+2348035550000");
    show();
    expect(await screen.findByRole("button", { name: /Phone number\s*\+2348035550000/ })).toBeTruthy();
    cleanup();
    window.localStorage.removeItem("gudmeal.contact-phone.v1");

    api.me.addresses.mockResolvedValue([home]);
    show();
    expect(await screen.findByRole("button", { name: /Phone number\s*08030000000/ })).toBeTruthy();
    expect(screen.queryByTestId("phone-problem")).toBeNull();
  });

  it("asks again with a new key after the API refused, and with the same key after a network error", async () => {
    api.me.addresses.mockResolvedValue([home]);
    show();
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);

    // The price quote ran out: the API refuses, and the page gets a new price.
    api.orders.create.mockRejectedValueOnce(new ApiError(409, "quote_expired", "Your price quote expired; please review your cart again"));
    fireEvent.click(payButton());
    expect(await screen.findByText(/Your price quote expired/)).toBeTruthy();
    await waitFor(() => expect(api.orders.quote).toHaveBeenCalledTimes(2));

    // The next press is a new request (new quote, new key); this time the network drops.
    api.orders.create.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops. Check your connection and try again."));
    await waitFor(() => expect(payButton().disabled).toBe(false));
    fireEvent.click(payButton());
    expect(await screen.findByText(/We couldn't reach Yummy Chops/)).toBeTruthy();

    // Trying again after the network error repeats the same request with the same key, so it cannot order twice.
    fireEvent.click(payButton());
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/o1"));
    const [refused, dropped, retried] = api.orders.create.mock.calls;
    expect([refused![0], dropped![0], retried![0]]).toEqual(["q1", "q2", "q2"]);
    expect(dropped![1]).not.toBe(refused![1]);
    expect(retried![1]).toBe(dropped![1]);
    expect(api.orders.checkout).toHaveBeenCalledTimes(1);
  });

  it("pays once for a cart with items from two shops: one quote and one order per shop, one checkout", async () => {
    saveCart([
      line("r1", "Ofada Hub", "ofada", "Ofada rice"),
      line("p1", "MedPlus", "para", "Paracetamol", 2),
      line("r1", "Ofada Hub", "water", "Table water"),
    ]);
    api.me.addresses.mockResolvedValue([home]);
    api.orders.create.mockImplementation(async (quote: string) => ({ id: `o-${quoteShop.get(quote)}` }));
    show();

    expect(await screen.findByText(/4 products from/)).toBeTruthy();
    expect(screen.getByText("2 shops")).toBeTruthy();
    // Plus is offered to customers who are not members.
    expect((await screen.findByRole("link", { name: "More info" })).getAttribute("href")).toBe("/plus");

    // Each shop has its own small summary, then the totals for all of them.
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);
    expect(payButton().textContent).toBe("Pay to order · ₦9,000");
    expect(screen.getAllByText("Shop total")).toHaveLength(2);
    expect(screen.getByText("Total to pay")).toBeTruthy();
    expect(screen.getByRole("region", { name: "MedPlus order" })).toBeTruthy();
    expect(within(screen.getByRole("region", { name: "Ofada Hub order" })).getByText("2 items")).toBeTruthy();
    const quoted = api.orders.quote.mock.calls.map(([req]) => req);
    expect(new Set(quoted.map((r) => r.restaurant_id))).toEqual(new Set(["r1", "p1"]));
    expect(quoted.filter((r) => r.restaurant_id === "r1").at(-1)!.lines).toEqual([
      { item_id: "ofada", quantity: 1, selections: [], notes: null }, { item_id: "water", quantity: 1, selections: [], notes: null },
    ]);
    expect(quoted.filter((r) => r.restaurant_id === "p1").at(-1)!.lines).toEqual([{ item_id: "para", quantity: 2, selections: [], notes: null }]);
    expect(quoted.every((r) => r.delivery_address?.line1 === "5 Admiralty Way")).toBe(true);

    // A voucher goes with the first shop's quote only.
    fireEvent.click(screen.getByRole("button", { name: /Got a promo code\?/ }));
    expect(screen.getByText(/Voucher applies to one shop's order/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Voucher code"), { target: { value: "welcome500" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() => expect(api.orders.quote).toHaveBeenCalledWith(expect.objectContaining({ restaurant_id: "r1", voucher_code: "WELCOME500" })));
    expect(api.orders.quote.mock.calls.filter(([r]) => r.restaurant_id === "p1").every(([r]) => r.voucher_code === null)).toBe(true);

    await waitFor(() => expect(payButton().disabled).toBe(false), ready);
    fireEvent.click(payButton());

    await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/cart"));
    expect(ordersPaidTogether("ref-cart")).toEqual(["o-r1", "o-p1"]); // for the page the customer comes back to
    expect(api.orders.create).toHaveBeenCalledTimes(2);
    const [first, second] = api.orders.create.mock.calls;
    expect([quoteShop.get(first![0]), quoteShop.get(second![0])]).toEqual(["r1", "p1"]);
    expect(first![1]).not.toBe(second![1]); // each order has its own key
    expect(api.orders.checkoutMany).toHaveBeenCalledTimes(1);
    expect(api.orders.checkoutMany).toHaveBeenCalledWith(["o-r1", "o-p1"], expect.stringMatching(/^checkout-/));
    expect(api.orders.checkout).not.toHaveBeenCalled();
    expect(JSON.parse(window.localStorage.getItem("gudmeal.cart.v2")!).items).toEqual([]);
  });

  it("when one shop's price changed, only that shop is priced again: the other shop's order is not made twice", async () => {
    saveCart([line("r1", "Ofada Hub", "ofada", "Ofada rice"), line("p1", "MedPlus", "para", "Paracetamol")]);
    api.me.addresses.mockResolvedValue([home]);
    api.orders.create.mockImplementation(async (quote: string) => ({ id: `o-${quote}` }));
    show();
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);
    const quotedFor = (shop: string) => api.orders.quote.mock.calls.filter(([r]) => r.restaurant_id === shop).length;
    const r1Before = quotedFor("r1");
    const p1Before = quotedFor("p1");

    // The first shop's order is made; the second shop's price changed.
    api.orders.create
      .mockImplementationOnce(async (quote: string) => ({ id: `o-${quote}` }))
      .mockRejectedValueOnce(new ApiError(409, "price_changed", "Prices changed since your quote; please review your cart"));
    fireEvent.click(payButton());
    expect(await screen.findByText(/Prices changed since your quote/)).toBeTruthy();
    await waitFor(() => expect(quotedFor("p1")).toBe(p1Before + 1));
    expect(quotedFor("r1")).toBe(r1Before);

    await waitFor(() => expect(payButton().disabled).toBe(false), ready);
    fireEvent.click(payButton());
    await waitFor(() => expect(api.orders.checkoutMany).toHaveBeenCalledTimes(1));
    const calls = api.orders.create.mock.calls.map((c) => c[0]);
    // The first shop's order comes from the same quote both times (the API gives back the same order).
    expect(quoteShop.get(calls[0]!)).toBe("r1");
    expect(calls[2]).toBe(calls[0]);
    expect(quoteShop.get(calls[3]!)).toBe("p1");
    expect(calls[3]).not.toBe(calls[1]);
    expect(api.orders.checkoutMany.mock.calls[0]![0]).toEqual([`o-${calls[0]}`, `o-${calls[3]}`]);
    expect(api.orders.cancel).not.toHaveBeenCalled(); // nothing was changed: paying again goes on with it
  });

  describe("an order that was made here and is not paid", () => {
    const offline = new ApiError(0, "network_error", "We couldn't reach Yummy Chops. Check your connection and try again.");
    const noPage = new ApiError(502, "payment_provider_error", "The payment page can't be opened right now.");
    const NOTICE = "We cancelled the order that was not paid. Nothing was charged.";
    /** The orders that the server has, and what was asked of it, one after the other. */
    let has: Map<string, { status: string; reference?: string }>;
    let asked: string[];
    /** The website keeps an answer for thirty seconds (components/providers.tsx). */
    const memory = () => new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 30_000 }, mutations: { retry: false } } });
    const open = () => [...has].filter(([, o]) => o.status !== "cancelled").map(([id]) => id);
    const payable = () => waitFor(() => expect(payButton().disabled).toBe(false), ready);
    /** Presses Pay, and the payment page can't be opened. */
    async function payInVain(why = noPage) {
      await payable();
      api.orders.checkout.mockRejectedValueOnce(why);
      fireEvent.click(payButton());
      expect(await screen.findByText(why.message)).toBeTruthy();
    }
    const change = () => fireEvent.click(screen.getByRole("radio", { name: "Pickup" }));

    beforeEach(() => {
      has = new Map();
      asked = [];
      for (const fn of [api.orders.get, api.orders.getQuote, api.orders.cancel, api.payments.verify]) fn.mockClear();
      api.me.addresses.mockResolvedValue([home]);
      api.orders.quote.mockImplementation(async (req) => {
        // As the server does: a voucher is on one order at a time.
        if (req.voucher_code && open().length) throw new ApiError(422, "voucher_invalid", "This voucher is on an order you have not paid for yet.");
        const q = quoteFor(req);
        asked.push(`price ${q.id}`);
        return q;
      });
      api.orders.create.mockImplementation(async (quote) => {
        const id = `o-${quote}`;
        asked.push(`order ${id}`);
        if (!has.has(id)) has.set(id, { status: "draft" });
        return { id };
      });
      api.orders.getQuote.mockImplementation(async (id) => ({ id, order_id: has.has(`o-${id}`) ? `o-${id}` : null }));
      api.orders.get.mockImplementation(async (id) => {
        asked.push(`look at ${id}`);
        return { id, status: has.get(id)!.status, payment: { reference: has.get(id)!.reference ?? null } };
      });
      api.orders.cancel.mockImplementation(async (id) => {
        asked.push(`cancel ${id}`);
        has.set(id, { status: "cancelled" });
        return { id, status: "cancelled" };
      });
      api.payments.verify.mockImplementation(async (reference) => { asked.push(`ask about ${reference}`); return { reference, status: "abandoned" }; });
    });
    afterEach(async () => {
      cleanup();
      await new Promise((done) => setTimeout(done)); // leaving the page calls off what is left
    });

    it("is called off before there is another price, so that nobody orders a thing twice", async () => {
      show();
      await payInVain();
      inSheet(/Any allergies\?/, () => type("Allergies", "peanuts"));
      expect((await screen.findByText(NOTICE, undefined, ready)).getAttribute("role")).toBe("status");
      await payable();
      expect(asked).toEqual(["price q1", "order o-q1", "look at o-q1", "cancel o-q1", "price q2"]);
      expect(api.orders.cancel).toHaveBeenCalledWith("o-q1", "Changed before it was paid");
      fireEvent.click(payButton());
      await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/o-q2"));
      expect(open()).toEqual(["o-q2"]);
      expect(screen.queryByText(NOTICE)).toBeNull();
    });

    it("also when only the number to call is changed, for an order that they collect", async () => {
      show();
      await payable();
      change();
      await waitFor(() => expect(api.orders.quote).toHaveBeenCalledTimes(2), ready);
      await payInVain();
      inSheet(/Phone number/, () => type("Phone number", "08031234567"));
      await waitFor(() => expect(api.orders.cancel).toHaveBeenCalledWith("o-q2", "Changed before it was paid"), ready);
      await payable();
      fireEvent.click(payButton());
      await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/o-q3"));
      expect(api.orders.create.mock.calls.at(-1)![3]).toBe("+2348031234567");
      expect(open()).toEqual(["o-q3"]);
    });

    it("gives its voucher back for the next price", async () => {
      show();
      await payable();
      fireEvent.click(screen.getByRole("button", { name: /Got a promo code\?/ }));
      fireEvent.change(screen.getByLabelText("Voucher code"), { target: { value: "welcome500" } });
      fireEvent.click(screen.getByRole("button", { name: "Apply" }));
      await waitFor(() => expect(api.orders.quote).toHaveBeenCalledTimes(2), ready);
      await payInVain();
      change();
      await waitFor(() => expect(api.orders.quote).toHaveBeenLastCalledWith(expect.objectContaining({ fulfillment: "pickup", voucher_code: "WELCOME500" })), ready);
      await payable();
      expect(screen.queryByText(/This voucher is on an order/)).toBeNull();
      expect(asked).toEqual(["price q1", "price q2", "order o-q2", "look at o-q2", "cancel o-q2", "price q3"]);
    });

    it("its price does not come back from memory: what was chosen before is priced anew", async () => {
      show(memory());
      await payInVain();
      change();
      await waitFor(() => expect(asked.at(-1)).toBe("price q2"), ready);
      fireEvent.click(screen.getByRole("radio", { name: "Delivery" }));
      await waitFor(() => expect(asked.at(-1)).toBe("price q3"), ready);
      await payable();
      fireEvent.click(payButton());
      await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/o-q3"));
      expect(open()).toEqual(["o-q3"]);
    });

    it("is called off at the latest when they pay for another price that was still in memory", async () => {
      show(memory());
      await payable();
      change();
      await waitFor(() => expect(asked.at(-1)).toBe("price q2"), ready);
      await payInVain();
      fireEvent.click(screen.getByRole("radio", { name: "Delivery" })); // q1 is still there
      await payable();
      fireEvent.click(payButton());
      await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/o-q1"));
      expect(asked).toEqual(["price q1", "price q2", "order o-q2", "look at o-q2", "cancel o-q2", "order o-q1"]);
    });

    it("with several shops: is called off when they go back to the cart for what the other shop has not", async () => {
      saveCart([line("r1", "Ofada Hub", "ofada", "Ofada rice"), line("g1", "Fresh Mart", "milk", "Milk")]);
      const qc = memory();
      const page = show(qc);
      await payable();
      const order = api.orders.create.getMockImplementation()!;
      api.orders.create.mockImplementationOnce(order)
        .mockRejectedValueOnce(new ApiError(409, "item_unavailable", "Milk is sold out", { item_id: "milk" }));
      fireEvent.click(payButton());
      fireEvent.click(await screen.findByRole("button", { name: "Back to the cart" }));
      expect(push).toHaveBeenCalledWith("/cart");
      expect(open()).toEqual(["o-q1"]);
      page.unmount(); // the cart opens
      await waitFor(() => expect(api.orders.cancel.mock.calls).toEqual([["o-q1", "Not paid at checkout"]]));

      show(qc); // the same things again: the shop has milk after all
      await payable();
      fireEvent.click(payButton());
      await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/cart"));
      expect(open()).toEqual(["o-q3", "o-q4"]);
      expect(api.orders.checkoutMany.mock.calls.at(-1)![0]).toEqual(["o-q3", "o-q4"]);
    });

    it("so are all of them when something is sold out before they are paid", async () => {
      saveCart([line("r1", "Ofada Hub", "ofada", "Ofada rice"), line("g1", "Fresh Mart", "milk", "Milk")]);
      const page = show();
      await payable();
      api.orders.checkoutMany.mockRejectedValueOnce(new ApiError(409, "no_longer_available", "Milk is sold out at Fresh Mart now.", { items: ["Milk"] }));
      fireEvent.click(payButton());
      expect(await screen.findByText("Milk is sold out at Fresh Mart now.")).toBeTruthy();
      expect(open()).toEqual(["o-q1", "o-q2"]);
      page.unmount();
      await waitFor(() => expect(open()).toEqual([]));
    });

    it("is not cancelled when it has been paid after all: it is shown, and its things are not ordered again", async () => {
      saveCart([line("r1", "Ofada Hub", "ofada", "Ofada rice"), line("g1", "Fresh Mart", "milk", "Milk")]);
      show();
      await payable();
      api.orders.checkoutMany.mockRejectedValueOnce(noPage);
      fireEvent.click(payButton());
      expect(await screen.findByText(noPage.message)).toBeTruthy();
      has.set("o-q1", { status: "submitted_to_restaurant", reference: "ref-1" }); // from Orders, in another tab
      change();
      await waitFor(() => expect(replace).toHaveBeenCalledWith("/orders/o-q1"), ready);
      expect(api.orders.cancel.mock.calls.map(([id]) => id)).toEqual(["o-q2"]);
      const left = (JSON.parse(window.localStorage.getItem("gudmeal.cart.v2")!) as { items: { name: string }[] }).items;
      expect(left.map((i) => i.name)).toEqual(["Milk"]);
    });

    it("asks the payment company first when its payment was begun", async () => {
      show();
      await payInVain(offline); // the answer got lost: nobody knows whether the page can be paid on
      has.set("o-q1", { status: "pending_payment", reference: "ref-1" });
      api.payments.verify.mockImplementationOnce(async (reference) => { asked.push(`ask about ${reference}`); return { reference, status: "succeeded" }; });
      change();
      await waitFor(() => expect(replace).toHaveBeenCalledWith("/orders/o-q1"), ready);
      expect(asked).toEqual(["price q1", "order o-q1", "look at o-q1", "ask about ref-1"]);
      cleanup();

      saveCart([line("r1", "Ofada Hub", "ofada", "Ofada rice")]);
      show();
      await payInVain(offline);
      has.set("o-q2", { status: "pending_payment", reference: "ref-2" });
      asked = [];
      change();
      await waitFor(() => expect(asked).toEqual(["look at o-q2", "ask about ref-2", "cancel o-q2", "price q3"]), ready);
    });

    it("keeps nobody from ordering when it can't be called off, and is tried again when they pay", async () => {
      show();
      await payInVain();
      api.orders.get.mockRejectedValueOnce(offline);
      change();
      await waitFor(() => expect(asked).toEqual(["price q1", "order o-q1", "price q2"]), ready);
      await payable();
      expect(screen.queryByText(NOTICE)).toBeNull();
      expect(open()).toEqual(["o-q1"]);
      fireEvent.click(payButton());
      await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/o-q2"));
      expect(asked.slice(3)).toEqual(["look at o-q1", "cancel o-q1", "order o-q2"]);
      expect(open()).toEqual(["o-q2"]);
    });

    it("holds up the next price for ten seconds at most", async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      try {
        show();
        await payInVain();
        api.orders.cancel.mockImplementationOnce(() => new Promise(() => {})); // a line that is there and carries nothing
        change();
        await waitFor(() => expect(api.orders.cancel).toHaveBeenCalled(), ready);
        expect(api.orders.quote).toHaveBeenCalledTimes(1);
        await act(() => vi.advanceTimersByTimeAsync(10_000));
        await waitFor(() => expect(api.orders.quote).toHaveBeenCalledTimes(2), ready);
      } finally {
        vi.useRealTimers();
      }
    });

    it("is found when the answer to ordering got lost, and one that never arrived is not made", async () => {
      show();
      await payable();
      api.orders.create.mockImplementationOnce(async (quote) => { has.set(`o-${quote}`, { status: "draft" }); throw offline; });
      fireEvent.click(payButton());
      expect(await screen.findByText(offline.message)).toBeTruthy();
      change();
      await waitFor(() => expect(asked).toEqual(["price q1", "look at o-q1", "cancel o-q1", "price q2"]), ready);
      await payable();
      api.orders.create.mockRejectedValueOnce(offline);
      fireEvent.click(payButton());
      expect(await screen.findByText(offline.message)).toBeTruthy();
      fireEvent.click(screen.getByRole("radio", { name: "Delivery" }));
      await waitFor(() => expect(asked.at(-1)).toBe("price q3"), ready);
      expect([...has.keys()]).toEqual(["o-q1"]);
      expect(api.orders.cancel).toHaveBeenCalledTimes(1);
    });

    it("is remembered when the page is loaded again", async () => {
      const page = show();
      await payInVain();
      api.orders.get.mockRejectedValueOnce(offline); // it could not be called off as the page went
      page.unmount();
      await waitFor(() => expect(api.orders.get).toHaveBeenCalledTimes(1));
      expect(open()).toEqual(["o-q1"]);
      asked = [];
      show();
      expect(await screen.findByText(NOTICE, undefined, ready)).toBeTruthy();
      await payable();
      expect(asked).toEqual(["look at o-q1", "cancel o-q1", "price q2"]);
    });

    it("is left alone while it is being paid, and from the moment that its payment page opens", async () => {
      const page = show();
      await payable();
      let opened = () => {};
      const slow = new Promise<void>((done) => { opened = done; });
      const start = api.orders.checkout.getMockImplementation()!;
      api.orders.checkout.mockImplementationOnce(async (id, key) => { await slow; return start(id, key); });
      fireEvent.click(payButton());
      await waitFor(() => expect(api.orders.checkout).toHaveBeenCalled());
      change(); // too late
      await new Promise((done) => setTimeout(done, 50));
      expect(asked).toEqual(["price q1", "order o-q1"]);
      opened();
      await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/o-q1"));
      page.unmount();
      await new Promise((done) => setTimeout(done, 50));
      expect(api.orders.get).not.toHaveBeenCalled();
      expect(open()).toEqual(["o-q1"]);
    });

    it("was not paid in time: says so, and the next press orders for a new price", async () => {
      show();
      await payInVain();
      has.set("o-q1", { status: "cancelled" }); // by the server, after half an hour
      api.orders.checkout.mockRejectedValueOnce(new ApiError(409, "invalid_transition", "This order is already cancelled"));
      fireEvent.click(payButton());
      expect(await screen.findByText(/^This order was not paid in time, so it is cancelled\. Check the new price and order again\./)).toBeTruthy();
      await waitFor(() => expect(asked.at(-1)).toBe("price q2"), ready);
      expect(api.orders.cancel).not.toHaveBeenCalled();
      await payable();
      fireEvent.click(payButton());
      await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/o-q2"));
    });
  });

  it("a new address is saved once, even when paying is tried again", async () => {
    show();
    expect(await screen.findByText(/1 product from/)).toBeTruthy();
    fireEvent.click(await screen.findByRole("button", { name: /Add a delivery address/ }, ready));
    type("Street address", "12 Ogui Road");
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Done" }));
    inSheet(/Phone number/, () => type("Phone number", "08030000000"));
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);

    api.orders.checkout.mockRejectedValueOnce(new ApiError(400, "validation_failed", "Card payments are down for a moment"));
    fireEvent.click(payButton());
    expect(await screen.findByText(/Card payments are down/)).toBeTruthy();
    fireEvent.click(payButton());
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/o1"));
    expect(api.me.addAddress).toHaveBeenCalledTimes(1);
  });

  it("sends the allergy note with each shop's order, on that shop's first line", async () => {
    saveCart([
      line("r1", "Ofada Hub", "ofada", "Ofada rice", 1, "less pepper"),
      line("r1", "Ofada Hub", "water", "Table water"),
      line("p1", "MedPlus", "para", "Paracetamol"),
    ]);
    api.me.addresses.mockResolvedValue([home]);
    show();
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);

    inSheet(/Any allergies\?/, () => type("Allergies", "peanuts"));
    expect(screen.getByRole("button", { name: /Any allergies\?\s*peanuts/ })).toBeTruthy();
    const last = (shop: string) => api.orders.quote.mock.calls.filter(([r]) => r.restaurant_id === shop).at(-1)![0].lines;
    await waitFor(() => expect(last("p1")).toEqual([{ item_id: "para", quantity: 1, selections: [], notes: "Allergies: peanuts" }]), ready);
    expect(last("r1")).toEqual([
      { item_id: "ofada", quantity: 1, selections: [], notes: "Allergies: peanuts · less pepper" },
      { item_id: "water", quantity: 1, selections: [], notes: null },
    ]);
  });

  it("a long note about the food never cuts the allergy off", async () => {
    saveCart([line("r1", "Ofada Hub", "ofada", "Ofada rice", 1, "less pepper, ".repeat(15).trim())]);
    api.me.addresses.mockResolvedValue([home]);
    show();
    inSheet(/Any allergies\?/, () => type("Allergies", "peanuts, shellfish"));
    await waitFor(() => {
      const note = api.orders.quote.mock.calls.at(-1)?.[0].lines[0]!.notes ?? "";
      expect(note.startsWith("Allergies: peanuts, shellfish · less pepper")).toBe(true);
      expect(note.length).toBeLessThanOrEqual(200);
    }, ready);
  });

  it("the number for one order never replaces the one saved with the address", async () => {
    api.me.addresses.mockResolvedValue([home]);
    show();
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);
    inSheet(/Phone number/, () => type("Phone number", "08031234567"));
    await waitFor(() => expect(api.orders.quote.mock.calls.at(-1)![0].delivery_address).toMatchObject({ contact_phone: "+2348031234567" }), ready);
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);
    fireEvent.click(payButton());
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/o1"));
    expect(api.me.updateAddress).not.toHaveBeenCalled();
  });

  it("an order sent to somebody else's place leaves the Home address alone", async () => {
    api.me.addresses.mockResolvedValue([{ ...home, contact_phone: null }]);
    show();
    await waitFor(() => expect(api.orders.quote).toHaveBeenCalled(), ready);
    fireEvent.click(await screen.findByRole("button", { name: "Edit address" }));
    fireEvent.click(screen.getByRole("radio", { name: /New address/ }));
    type("Street address", "9 Ngozi Close");
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Done" }));
    inSheet(/Phone number/, () => type("Phone number", "08031234567"));
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);
    fireEvent.click(payButton());
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/o1"));
    expect(api.me.updateAddress).not.toHaveBeenCalled();
  });

  it("warns about a dish that has something the customer is allergic to", async () => {
    api.me.addresses.mockImplementation(async () => [home]);
    api.orders.quote.mockImplementationOnce(async (req: QuoteRequest) => ({
      ...quoteFor(req), allergy_warnings: [{ item: "Ofada rice", allergies: ["groundnuts", "milk"] }],
    }));
    show();
    const warning = await screen.findByRole("alert", { name: "Allergy warning" }, ready);
    expect(warning.textContent).toContain("Ofada rice may contain groundnuts and milk");
    expect(warning.textContent).toContain("Take it out of your cart unless you are sure you can have it. The shop reads what you write under “Any allergies?”.");
    expect(payButton().disabled).toBe(false); // a warning, not a lock: the shop may know better
  });

  it("a scheduled order is paid now, and the estimate says the day it is for", async () => {
    api.me.addresses.mockImplementation(async () => [home]);
    show();
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);
    fireEvent.click(screen.getByRole("button", { name: /^Standard/ }));
    fireEvent.click(screen.getByRole("radio", { name: /^Schedule/ }));
    await waitFor(() => expect(api.orders.quote.mock.calls.at(-1)![0].scheduled_for).not.toBeNull(), ready);
    expect(await screen.findByText(/Estimated arrival 24 Nov/, undefined, ready)).toBeTruthy();
    fireEvent.click(screen.getByRole("radio", { name: "Pickup" }));
    expect(await screen.findByText(/^Ready about 24 Nov/, undefined, ready)).toBeTruthy(); // nothing arrives
    fireEvent.click(screen.getByRole("radio", { name: "Delivery" }));
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);
    fireEvent.click(payButton());
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/o1"));
  });

  it("asks for prices at the scheduled time", async () => {
    api.me.addresses.mockResolvedValue([home]);
    show();
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);

    fireEvent.click(screen.getByRole("button", { name: /^Standard/ }));
    fireEvent.click(screen.getByRole("radio", { name: /Schedule/ }));
    const field = screen.getByLabelText<HTMLInputElement>("Date and time");
    const inLagos = (value: string) => new Date(`${value}:00+01:00`); // also when the device is set to another country's time
    const minutesAway = (inLagos(field.value).getTime() - Date.now()) / 60_000;
    expect(minutesAway).toBeGreaterThan(59); // an hour from now, or up to the next quarter
    expect(minutesAway).toBeLessThan(76);
    expect(screen.getByText("Nigerian time")).toBeTruthy();
    const value = new Date(Date.now() + 4 * 36e5).toISOString().slice(0, 16); // in three hours by a clock in Lagos
    fireEvent.change(field, { target: { value } });
    await waitFor(() => expect(api.orders.quote).toHaveBeenCalledWith(expect.objectContaining({ scheduled_for: inLagos(value).toISOString() })), ready);

    // Too soon: no price until the time is valid.
    fireEvent.change(screen.getByLabelText("Date and time"), { target: { value: "2020-01-01T10:00" } });
    expect(screen.getByText(/Choose a time from 30 minutes to 7 days from now to see your total/)).toBeTruthy();
    expect(payButton().disabled).toBe(true);
  });

  it("asks whether the address is right when it is far from where the customer is, before paying", async () => {
    browserLocation("granted");
    api.me.addresses.mockResolvedValue([home]);
    show();
    expect(await screen.findByText("Far from current location")).toBeTruthy();
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);

    fireEvent.click(payButton());
    const sheet = screen.getByRole("dialog", { name: "Far from current location" });
    expect(within(sheet).getByText("Is this address correct?")).toBeTruthy();
    expect(within(sheet).getByText("Home")).toBeTruthy();
    expect(api.orders.create).not.toHaveBeenCalled();

    // "Edit address" opens the address picker instead.
    fireEvent.click(within(sheet).getByRole("button", { name: "Edit address" }));
    fireEvent.click(within(screen.getByRole("dialog", { name: "Delivery address" })).getByRole("button", { name: "Done" }));

    fireEvent.click(payButton());
    fireEvent.click(within(screen.getByRole("dialog", { name: "Far from current location" })).getByRole("button", { name: /^Pay to order/ }));
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/o1"));
    expect(api.orders.create).toHaveBeenCalledTimes(1);
  });

  it("never asks the browser for the location just for this, and pays straight away when the address is near", async () => {
    const asked = browserLocation("prompt");
    api.me.addresses.mockResolvedValue([home]);
    show();
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);
    expect(asked).not.toHaveBeenCalled();
    cleanup();

    browserLocation("granted", { latitude: 6.448, longitude: 3.4725 }); // at home
    show();
    await waitFor(() => expect(payButton().disabled).toBe(false), ready);
    expect(screen.queryByText("Far from current location")).toBeNull();
    fireEvent.click(payButton());
    expect(screen.queryByRole("dialog")).toBeNull();
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/o1"));
  });
});
