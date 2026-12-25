import type { GroupOrder } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const member = { is_host: false, me: false, ready: true, items: 1, items_kobo: 300_000 };
const share = { items_kobo: 300_000, status: "unpaid" as const, paid_by_host: false };
const ordered: GroupOrder = {
  id: "g1", code: "AB3K7P", status: "ordered", split_mode: "each", is_host: true, host_name: "Ada",
  restaurant: { id: "r1", name: "Jollof Junction" }, vertical: "food", fulfillment: "delivery", delivery_area: "Lekki Phase 1",
  members: [{ ...member, uid: "cust-1", name: "Ada", is_host: true, me: true }, { ...member, uid: "cust-2", name: "Bayo" }], max_members: 10,
  lines: [], estimated_items_kobo: 600_000, expires_at: "2026-12-25T15:00:00Z",
  order: {
    id: "o1", short_code: "GM12AB", status: "pending_payment", total_kobo: 750_000,
    breakdown: {
      subtotal_kobo: 600_000, delivery_fee_kobo: 100_000, service_fee_kobo: 50_000, small_order_fee_kobo: 0, vat_kobo: 0, discount_kobo: 0,
      total_kobo: 750_000, discount_funded_by: null, voucher_code: null,
    },
  },
  total_kobo: 750_000,
  shares: [{ ...share, uid: "cust-1", name: "Ada", me: true, amount_kobo: 375_000 }, { ...share, uid: "cust-2", name: "Bayo", me: false, amount_kobo: 375_000 }],
  my_share: { amount_kobo: 375_000, items_kobo: 300_000, status: "unpaid" }, paid_kobo: 0, remaining_kobo: 750_000,
  pay_by: "2026-12-25T13:30:00Z", can_pay: true, can_cover_rest: true, cancel_reason: null,
};
let group = ordered;
const payment = { provider: "paystack", reference: "YC-G-1", authorization_url: "https://checkout.test/share", amount_kobo: 375_000 };
const goTo = vi.fn();
const api = {
  groups: { get: vi.fn(async () => group), pay: vi.fn(async (_id: string, _key: string, _body: object) => ({ payment, group })) },
  orders: { checkout: vi.fn(async (_id: string, _key: string) => ({ ...payment, order_id: "o1", status: "pending_payment", authorization_url: "https://checkout.test/o1" })) },
  catalog: { restaurant: vi.fn() },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a> }));
vi.mock("@/components/item-dialog", () => ({ ItemDialog: () => null }));

const { GroupView } = await import("./group-view");

function show(over: Partial<GroupOrder> = {}) {
  group = { ...ordered, ...over };
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><GroupView id="g1" /></QueryClientProvider>);
}

beforeEach(() => vi.stubGlobal("location", Object.assign(new URL("http://localhost:3000/group/g1"), { assign: goTo })));
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("paying for a group order", () => {
  it("a share, and the rest of the bill, are paid on the payment page", async () => {
    show();
    const mine = await screen.findByRole("button", { name: "Pay my share · ₦3,750" });
    expect(screen.getByText("Card, bank transfer or USSD on a secure payment page")).toBeTruthy();
    expect(screen.queryByRole("radio")).toBeNull();
    expect(document.body.textContent).not.toMatch(/wallet|cash/i);
    fireEvent.click(mine);
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/share"));
    expect(api.groups.pay).toHaveBeenLastCalledWith("g1", expect.stringMatching(/^share-/), { cover_rest: false });

    fireEvent.click(screen.getByRole("button", { name: "Pay the rest · ₦7,500" }));
    await waitFor(() => expect(goTo).toHaveBeenCalledTimes(2));
    expect(api.groups.pay).toHaveBeenLastCalledWith("g1", expect.stringMatching(/^rest-/), { cover_rest: true });
  });

  it("a host who pays for everyone pays the whole order there", async () => {
    show({ split_mode: "host", order: { ...ordered.order!, status: "draft" }, can_pay: false, can_cover_rest: false });
    fireEvent.click(await screen.findByRole("button", { name: "Pay ₦7,500" }));
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("https://checkout.test/o1"));
    expect(api.orders.checkout).toHaveBeenCalledWith("o1", expect.stringMatching(/^checkout-/));
    expect(screen.getAllByText("Card, bank transfer or USSD on a secure payment page")).toHaveLength(1);
  });
});
