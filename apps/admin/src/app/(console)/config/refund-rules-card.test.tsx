import { ApiError, type PricingConfig, type RefundRule } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

const all = (over: Partial<RefundRule> = {}): RefundRule => ({ food: 100, delivery: 100, fees: 100, liability: "platform", auto: false, pay_shop: 0, pay_rider: 0, ...over });
const items = (over: Partial<RefundRule> = {}) => all({ delivery: 0, fees: 0, ...over });
/** The server's own rules, as `GET /v1/admin/config/pricing` answers (ADR-0041). */
const RULES: Record<string, RefundRule> = {
  customer_cancelled: all({ auto: true }), cancelled_after_accept: all({ auto: true }), shop_rejected: all({ auto: true }), shop_timeout: all({ auto: true }),
  shop_cannot_fulfil: all({ auto: true }), no_rider: all({ auto: true, pay_shop: 100 }), cancelled_after_preparation: all({ pay_shop: 100, pay_rider: 100 }),
  not_delivered: all({ pay_shop: 100 }), duplicate_payment: all({ auto: true }), late_payment: all({ auto: true }), payment_mismatch: all({ auto: true }),
  missing_item: items({ liability: "restaurant" }), wrong_item: items({ liability: "restaurant" }), quality: items({ liability: "restaurant" }), damaged: items(),
  late_delivery: all({ food: 0, fees: 0 }), chargeback: all(), other: items(),
};
const BEFORE: PricingConfig = {
  version: 7, default_commission_bps: 1500, service_fee_bps: 500, vat_bps: 750, service_fee_min_kobo: 10_000, service_fee_max_kobo: 100_000,
  small_order_threshold_kobo: 200_000, small_order_fee_kobo: 30_000, avg_speed_kmh: "18", dispatch_buffer_minutes: 5,
  zones: [{ id: "lekki", name: "Lekki", center: { lat: 6.44, lng: 3.47 }, radius_km: 12, is_active: true, surge_bps: 10_000 }],
  delivery: { base_kobo: 50_000, per_km_kobo: 15_000, min_kobo: 60_000, max_kobo: 400_000, road_factor: "1.35" },
  rider_pay: { base_kobo: 40_000, per_km_kobo: 10_000, min_kobo: 50_000 },
  parcel: {
    base_by_size_kobo: { small: 100_000, medium: 150_000, large: 250_000 }, per_km_kobo: 15_000, min_kobo: 100_000, max_kobo: 1_500_000,
    service_fee_kobo: 10_000, rider_bonus_by_size_kobo: { small: 0, medium: 20_000, large: 50_000 },
  },
};
const PRICING: PricingConfig = { ...BEFORE, refunds: { rules: RULES } };
let stored: PricingConfig = PRICING;
let permissions: string[] = [];
const api = {
  me: { get: vi.fn(async () => ({ permissions })) },
  admin: {
    pricing: vi.fn(async () => stored),
    updatePricing: vi.fn(async (config: PricingConfig) => { stored = { ...config, version: config.version + 1 }; return stored; }),
    operationsConfig: vi.fn(async () => ({ version: 1, defaults: {} })),
    flags: vi.fn(async () => ({})),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));

const { default: ConfigPage } = await import("./page");
async function show() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}><ConfigPage /></QueryClientProvider>,
  );
  return screen.findByRole<HTMLButtonElement>("button", { name: "Publish pricing v8" });
}
const card = () => within(screen.getByRole("heading", { name: "Refund rules" }).parentElement!.parentElement!);
const rule = (reason: string) => within(screen.getByRole("group", { name: reason }));
const field = (reason: string, label: string) => rule(reason).getByLabelText<HTMLInputElement>(label);
const fill = (reason: string, label: string, value: string) => fireEvent.change(field(reason, label), { target: { value } });
const BACK = ["Items back (%)", "Delivery back (%)", "Fees back (%)"];
const PAID = ["The shop still gets (%)", "The rider still gets (%)"];
const WHO = "Who bears it";
const BY_ITSELF = "Without asking anybody";
/** What can be changed for a reason. */
const open = (reason: string) => [...BACK, WHO, ...PAID, BY_ITSELF].filter((label) => !field(reason, label).disabled);

beforeEach(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
  stored = PRICING;
  permissions = ["config:read", "config:write"];
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("the prices", () => {
  const price = (label: string) => screen.getByLabelText<HTMLInputElement>(label);
  const enter = (label: string, value: string) => fireEvent.change(price(label), { target: { value } });
  const COMMISSION = "Commission from shops (%)";
  const FACTOR = "Busy-time factor: Lekki";

  it("are never published with a field that somebody emptied: that is no 0", async () => {
    const publish = await show();
    expect(screen.getByText(/^Example: for a shop 5 km away/)).toBeTruthy();
    for (const [label, before] of [[COMMISSION, "15"], ["Delivery: start (₦)", "500"], ["Extra for the rider, small (₦)", "0"], [FACTOR, "1"]] as const) {
      expect(price(label).value).toBe(before);
      enter(label, "");
      expect([price(label).value, price(label).getAttribute("aria-invalid"), screen.getByRole("alert").textContent]).toEqual(["", "true", "Enter a number"]);
      expect([publish.disabled, screen.queryByText("A field is empty. Enter a number there first.")]).toEqual([true, expect.anything()]);
      expect(screen.queryByText(/NaN/)).toBeNull();
      fireEvent.click(publish);
      enter(label, before);
      expect([publish.disabled, screen.queryByRole("alert"), screen.queryByText(/^A field is empty/)]).toEqual([false, null, null]);
    }
    expect(api.admin.updatePricing).not.toHaveBeenCalled();
    enter("Small-order fee (₦)", "0"); // a 0 that somebody typed is one
    enter("Service fee (%)", "4.5");
    enter(FACTOR, "1.5");
    fireEvent.click(publish);
    await screen.findByText("Saved as version 8.");
    expect(api.admin.updatePricing.mock.calls).toEqual([[{ ...PRICING, small_order_fee_kobo: 0, service_fee_bps: 450, zones: [{ ...PRICING.zones[0]!, surge_bps: 15_000 }] }]]);
  });

  it("ask once more before a commission of 0 % goes out", async () => {
    const publish = await show();
    enter(COMMISSION, "0");
    fireEvent.click(publish);
    const question = within(screen.getByRole("dialog", { name: "Publish a commission of 0 %?" }));
    expect(question.getByText("Shops without a commission of their own then pay nothing.")).toBeTruthy();
    fireEvent.click(question.getByRole("button", { name: "Cancel" }));
    expect([screen.queryByRole("dialog"), api.admin.updatePricing.mock.calls, price(COMMISSION).value]).toEqual([null, [], "0"]);
    fireEvent.click(publish);
    fireEvent.click(screen.getByRole("button", { name: "Publish 0 %" }));
    await screen.findByText("Saved as version 8.");
    expect(api.admin.updatePricing.mock.calls).toEqual([[{ ...PRICING, default_commission_bps: 0 }]]);
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("the refund rules", () => {
  it("say for each reason what goes back, who bears it and who is paid all the same", async () => {
    await show();
    expect(card().getAllByRole("group").map((group) => group.querySelector("legend")!.textContent)).toEqual([
      "Cancelled before the shop accepted", "Cancelled after the shop accepted", "The shop could not take it", "The shop did not answer in time",
      "The shop could not finish it", "No rider was found", "Cancelled after it was prepared", "It never arrived", "Something was missing", "The wrong thing came",
      "Bad or spoiled", "Damaged on the way", "It came very late", "Something else", "Paid twice", "Paid after it was cancelled", "Another amount than was asked for",
    ]);
    const values = (reason: string) => [...BACK, WHO, ...PAID].map((label) => field(reason, label).value);
    expect(values("It came very late")).toEqual(["0", "100", "0", "platform", "0", "0"]);
    expect(values("Something was missing")).toEqual(["100", "0", "0", "restaurant", "0", "0"]);
    expect(values("No rider was found")).toEqual(["100", "100", "100", "platform", "100", "0"]);
    expect([field("No rider was found", BY_ITSELF).checked, field("It never arrived", BY_ITSELF).checked]).toEqual([true, false]);
    // The bank decides: there is nothing to choose.
    const bank = card().getByRole("heading", { name: "The customer's bank took it back" }).parentElement!;
    expect(bank.textContent).toContain("The bank decides how much, and Yummy Chops bears it.");
    expect(within(bank).queryAllByRole("spinbutton")).toEqual([]);
  });

  it("can't be changed where the server wants everything back, or where it would change nothing", async () => {
    await show();
    expect(open("Cancelled before the shop accepted")).toEqual([WHO, ...PAID, BY_ITSELF]);
    expect(open("No rider was found")).toEqual([WHO, ...PAID, BY_ITSELF]);
    // Our team asks for these: somebody always has to agree.
    expect(open("Cancelled after it was prepared")).toEqual([WHO, ...PAID]);
    expect(open("It never arrived")).toEqual([WHO, ...PAID]);
    // Completed: the shop and the rider were paid already.
    for (const reason of ["Something was missing", "It came very late", "Something else"]) expect(open(reason)).toEqual([...BACK, WHO]);
    for (const reason of ["Paid twice", "Paid after it was cancelled", "Another amount than was asked for"]) {
      expect(open(reason)).toEqual([]);
      expect(rule(reason).getByText("All of it goes back at once, and Yummy Chops bears it.")).toBeTruthy();
    }
  });

  it("are saved with the prices, once, in the version that was loaded, and all the others stay as they are", async () => {
    const publish = await show();
    fill("Bad or spoiled", "Delivery back (%)", "50");
    fill("Bad or spoiled", WHO, "platform");
    fill("No rider was found", "The rider still gets (%)", "25");
    fireEvent.click(field("No rider was found", BY_ITSELF));
    fireEvent.change(screen.getByLabelText("Small-order fee (₦)"), { target: { value: "250" } });
    fireEvent.click(publish);
    fireEvent.click(publish);
    expect((await screen.findByText("Saved as version 8.")).getAttribute("role")).toBe("status");
    expect(api.admin.updatePricing.mock.calls).toEqual([[{
      ...PRICING, small_order_fee_kobo: 25_000,
      refunds: { rules: { ...RULES, quality: items({ delivery: 50 }), no_rider: all({ pay_shop: 100, pay_rider: 25 }) } },
    }]]);
    expect(await screen.findByRole("button", { name: "Publish pricing v9" })).toBeTruthy();
    expect(field("Bad or spoiled", "Delivery back (%)").value).toBe("50");
    fill("Something else", "Items back (%)", "80");
    expect(screen.queryByText("Saved as version 8.")).toBeNull(); // this is not saved yet
  });

  it("take whole numbers from 0 to 100 only", async () => {
    const publish = await show();
    for (const wrong of ["101", "-1", "12.5", ""]) {
      fill("Something else", "Items back (%)", wrong);
      expect(field("Something else", "Items back (%)").value).toBe(wrong);
      expect(rule("Something else").getByRole("alert").textContent).toBe("0 to 100");
      expect(screen.getByText("Enter whole numbers from 0 to 100 in the refund rules.")).toBeTruthy();
      expect(publish.disabled).toBe(true);
    }
    fill("Something else", "Items back (%)", "0");
    expect(rule("Something else").queryByRole("alert")).toBeNull();
    expect(publish.disabled).toBe(false);
    expect(api.admin.updatePricing).not.toHaveBeenCalled();
  });

  it.each([
    [new ApiError(409, "conflict", "The pricing was changed after you opened this page. Reload it and make your changes again."), "Someone else changed the settings. Reload and try again."],
    [new ApiError(422, "validation_failed", "“It never arrived”: the customer gets everything back when an order never arrives", { field: "refunds.rules.not_delivered" }), "“It never arrived”: the customer gets everything back when an order never arrives"],
  ])("say what the server says when it does not take them, and keep what was typed (%#)", async (error, words) => {
    const publish = await show();
    fill("Something else", "Items back (%)", "80");
    api.admin.updatePricing.mockRejectedValueOnce(error);
    fireEvent.click(publish);
    expect(await screen.findByText(words)).toBeTruthy();
    expect(field("Something else", "Items back (%)").value).toBe("80");
    expect(screen.queryByText(/^Saved as version/)).toBeNull();
    await waitFor(() => expect(publish.disabled).toBe(false));
    fill("Something else", "Items back (%)", "90");
    expect(screen.queryByText(words)).toBeNull();
  });

  it("work with a server that knows less, and with one that knows more", async () => {
    stored = BEFORE;
    fireEvent.click(await show());
    await waitFor(() => expect(api.admin.updatePricing.mock.calls).toEqual([[BEFORE]]));
    expect(screen.queryByRole("heading", { name: "Refund rules" })).toBeNull();
    cleanup();

    stored = { ...BEFORE, refunds: { rules: { bad_weather: all(), other: items() } } };
    await show();
    expect(card().getAllByRole("group").map((group) => group.querySelector("legend")!.textContent)).toEqual(["Something else", "bad weather"]);
    expect(open("bad weather")).toEqual([...BACK, WHO, ...PAID, BY_ITSELF]); // only the server knows what can't be changed
  });

  it("can be read by finance, who can't change them", async () => {
    permissions = ["config:read"];
    render(<QueryClientProvider client={new QueryClient()}><ConfigPage /></QueryClientProvider>);
    expect(await screen.findByRole("heading", { name: "Refund rules" })).toBeTruthy();
    await waitFor(() => expect(api.me.get).toHaveBeenCalled());
    await new Promise((done) => setTimeout(done, 20));
    expect(field("Something else", "Items back (%)").closest("fieldset[disabled]")).toBeTruthy();
    expect([field("No rider was found", BY_ITSELF), screen.getByRole<HTMLInputElement>("switch", { name: "Active" })].map((toggle) => toggle.disabled)).toEqual([true, true]);
    expect(screen.queryByRole("button", { name: /Publish/ })).toBeNull();
  });
});
