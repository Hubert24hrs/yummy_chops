import { ApiError, type Quote, type QuoteRequest } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/** Where the browser is sent to pay. */
const goTo = vi.fn();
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
const api = {
  request: vi.fn(async (_method: string, _path: string, _init?: { body?: unknown }) => ({})),
  me: { addresses: vi.fn(async () => [] as object[]), addAddress: vi.fn(async (a: object) => ({ id: "a1", ...a })) },
  rewards: { vouchers: vi.fn(async () => [] as object[]) },
  orders: {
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
  },
  places: { suggestions: vi.fn(async () => ({ suggestions: [] })), details: vi.fn(), reverse: vi.fn() },
  plus: { get: vi.fn(async () => ({ member: false, membership: null, plan: { enabled: true } })) },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));
// A guest (ADR-0032): checkout works with no sign-in.
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: { uid: "u1", isAnonymous: true }, isGuest: true, loading: false }) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }), usePathname: () => "/checkout" }));
vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode; "aria-label"?: string }) =>
    <a href={href} aria-label={rest["aria-label"]}>{children}</a>,
}));

const { default: CheckoutPage } = await import("./page");
const { CartProvider } = await import("@/lib/cart");
const { LocationProvider } = await import("@/lib/location");
const { ordersPaidTogether } = await import("@/components/payment-page");

function show(qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })) {
  return render(
    <QueryClientProvider client={qc}><LocationProvider><CartProvider><CheckoutPage /></CartProvider></LocationProvider></QueryClientProvider>,
  );
}

/** Types into a field one letter at a time, as a person does. */
function type(label: string, text: string) {
  const field = screen.getByLabelText(label);
  for (let i = 1; i <= text.length; i++) fireEvent.change(field, { target: { value: text.slice(0, i) } });
}
const payButton = () => screen.getByRole("button", { name: /^Pay\b/ }) as HTMLButtonElement;
const ready = { timeout: 4000 };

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
  Reflect.deleteProperty(navigator, "permissions");
  Reflect.deleteProperty(navigator, "geolocation");
  api.me.addresses.mockImplementation(async () => []);
  api.orders.create.mockImplementation(async () => ({ id: "o1" }));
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

    fireEvent.click(await screen.findByRole("button", { name: /Add a delivery address/ }));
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
      line1: "12 Ogui Road", area: "Independence Layout", city: "Enugu", state: "Enugu",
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

  it("delivery needs a phone number: Pay waits for it, then it goes with the order and the quote and is remembered", async () => {
    api.me.addresses.mockResolvedValue([{ ...home, contact_phone: null }]);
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
    await waitFor(() => expect(api.request).toHaveBeenCalledWith("PUT", "/v1/me/addresses/a1", {
      body: expect.objectContaining({ line1: "5 Admiralty Way", contact_phone: "+2348031234567" }),
    }));
    expect(api.request.mock.calls[0]![2]!.body).not.toHaveProperty("id");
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
  });

  it("a new address is saved once, even when paying is tried again", async () => {
    show();
    expect(await screen.findByText(/1 product from/)).toBeTruthy();
    fireEvent.click(await screen.findByRole("button", { name: /Add a delivery address/ }));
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
    expect(api.request).not.toHaveBeenCalled();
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
    expect(api.request).not.toHaveBeenCalled();
  });

  it("warns about a dish that has something the customer is allergic to", async () => {
    api.me.addresses.mockImplementation(async () => [home]);
    api.orders.quote.mockImplementationOnce(async (req: QuoteRequest) => ({
      ...quoteFor(req), allergy_warnings: [{ item: "Ofada rice", allergies: ["groundnuts", "milk"] }],
    }));
    show();
    const warning = await screen.findByRole("alert", { name: "Allergy warning" }, ready);
    expect(warning.textContent).toContain("Ofada rice may contain groundnuts and milk");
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
    const d = new Date(Date.now() + 3 * 60 * 60_000);
    const pad = (n: number) => String(n).padStart(2, "0");
    const value = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
    fireEvent.change(screen.getByLabelText("Date and time"), { target: { value } });
    await waitFor(() => expect(api.orders.quote).toHaveBeenCalledWith(expect.objectContaining({ scheduled_for: new Date(value).toISOString() })), ready);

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
