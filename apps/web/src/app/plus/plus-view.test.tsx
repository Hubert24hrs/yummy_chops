import { ApiError, type PlusOverview } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const plan: PlusOverview["plan"] = {
  enabled: true, price_kobo: 150_000, vat_kobo: 10_465, period_days: 30, free_delivery_min_subtotal_kobo: 300_000,
  service_fee_discount_bps: 5_000, points_multiplier: 2, verticals: ["food"], benefits: ["Free delivery on Food orders of ₦3,000 or more"],
};
const membership: NonNullable<PlusOverview["membership"]> = {
  status: "active", member_since: "2026-11-01", paid_through: "2026-12-28", paid_through_text: "Mon 28 Dec 2026", days_left: 3, can_renew: true, periods: 2,
  savings_kobo: 245_000,
};
let overview: PlusOverview = { plan, member: false, membership: null };
const goTo = vi.fn();
const api = {
  plus: {
    get: vi.fn(async () => overview),
    subscribe: vi.fn(async (_key: string) => ({
      ...overview, payment: { provider: "paystack", reference: "YC-P-1", authorization_url: "https://checkout.test/plus", amount_kobo: 150_000 },
    })),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));

const { PlusView } = await import("./plus-view");

function show(data: PlusOverview) {
  overview = data;
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}><PlusView /></QueryClientProvider>);
}

beforeEach(() => vi.stubGlobal("location", Object.assign(new URL("http://localhost:3000/plus"), { assign: goTo })));
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("joining Yummy Chops Plus", () => {
  it("is paid for on the payment page, one period at a time", async () => {
    show({ plan, member: false, membership: null });
    const join = await screen.findByRole("button", { name: "Join for ₦1,500" });
    expect(screen.getByText("Card, bank transfer or USSD on a secure payment page")).toBeTruthy();
    expect(screen.getByText(/last 30 days\. We remind you once before they end, and you renew by paying again\./)).toBeTruthy();
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(document.body.textContent).not.toMatch(/wallet|auto-renew|automatic/i);

    api.plus.subscribe.mockRejectedValueOnce(new ApiError(400, "validation_failed", "Yummy Chops Plus is not available right now"));
    fireEvent.click(join);
    expect((await screen.findByRole("alert")).textContent).toBe("Yummy Chops Plus is not available right now");
    expect(goTo).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Join for ₦1,500" }));
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/plus"));
    const [refused, sent] = api.plus.subscribe.mock.calls;
    expect(sent![0]).toMatch(/^plus-/);
    expect(sent![0]).not.toBe(refused![0]); // trying again after a refusal is a new request
  });

  it("a member renews by paying again near the end of the period", async () => {
    show({ plan, member: true, membership });
    expect(await screen.findByText("Your next 30 days start when the current ones end.", { exact: false })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Renew for ₦1,500" }));
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/plus"));
  });

  it("a member early in the period has nothing to pay", async () => {
    show({ plan, member: true, membership: { ...membership, days_left: 20, can_renew: false } });
    expect(await screen.findByText("20 days left · we remind you before it ends")).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
    expect(document.body.textContent).not.toMatch(/wallet|auto-renew/i);
  });
});
