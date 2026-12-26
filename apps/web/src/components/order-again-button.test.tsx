import { ApiError, type Order } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const push = vi.fn();
const api = { orders: { reorderLines: vi.fn() } };
const restaurant = vi.fn(async (_id: string): Promise<object> => menu);
vi.mock("@/lib/api", () => ({ useApi: () => api, publicApi: { catalog: { restaurant: (id: string) => restaurant(id) } } }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a> }));
const { OrderAgainButton } = await import("./order-again-button");
const { CartProvider, STORAGE_KEY, useCart } = await import("@/lib/cart");

const dish = (id: string, name: string, over: object = {}) => ({ id, name, price_kobo: 250_000, is_available: true, option_group_ids: [], ...over });
/** The shop's menu today: the rice costs 550_000, fish is 100_000 more. */
const menu = {
  restaurant: { id: "r1", name: "Jollof Junction" },
  sections: [{ category: {}, items: [dish("jollof", "Party Jollof Rice", { price_kobo: 550_000, option_group_ids: ["protein"] }), dish("chapman", "Chapman")] }],
  option_groups: {
    protein: { id: "protein", name: "Choose your protein", min_select: 1, max_select: 1, choices: [
      { id: "chicken", name: "Fried chicken", price_delta_kobo: 0, is_available: true }, { id: "fish", name: "Fish", price_delta_kobo: 100_000, is_available: true },
    ] },
  },
};
const fish = [{ group_id: "protein", choice_ids: ["fish"] }];
/** As the server sends it: which things and how many, without names and prices. */
const found = (over: object) => ({
  restaurant_id: "r1", restaurant_name: "Jollof Junction", vertical: "food", missing: [],
  lines: [{ item_id: "jollof", quantity: 2, selections: fish, notes: "Allergies: peanuts · less pepper" }, { item_id: "chapman", quantity: 1, selections: [], notes: null }], ...over,
});
const old = { id: "o1", lines: [{ item_id: "jollof", name: "Party Jollof Rice" }, { item_id: "chapman", name: "Chapman" }] } as Order;

const Notice = () => <p data-testid="notice">{useCart().notice?.text}</p>;
const qc = new QueryClient();
function show() {
  render(<QueryClientProvider client={qc}><CartProvider><OrderAgainButton order={old} /><Notice /></CartProvider></QueryClientProvider>);
  return screen.getByRole("button", { name: "Order again" });
}
const cart = () => (JSON.parse(window.localStorage.getItem(STORAGE_KEY)!) as { items: { item_id: string; name: string; quantity: number }[] }).items;
const notice = () => screen.getByTestId("notice").textContent;
const pressTwice = (el: HTMLElement) => act(() => { el.click(); el.click(); });

beforeEach(() => { restaurant.mockImplementation(async () => menu); });
afterEach(() => {
  cleanup();
  qc.clear();
  window.localStorage.clear();
  vi.resetAllMocks();
});

describe("Order again", () => {
  it("puts everything into the cart with today's names and prices, once, and opens it", async () => {
    qc.setQueryData(["restaurant", "r1"], { ...menu, sections: [] }); // the menu as it was read a while ago
    api.orders.reorderLines.mockResolvedValue(found({}));
    pressTwice(show());
    await waitFor(() => expect(push).toHaveBeenCalledWith("/cart"));
    expect(screen.getByRole("button", { name: "Order again" }).hasAttribute("disabled")).toBe(true); // busy until the cart is open
    expect(api.orders.reorderLines.mock.calls).toEqual([["o1"]]);
    expect(cart()).toEqual([
      { key: "r1/jollof#protein:fish#Allergies: peanuts · less pepper", restaurant_id: "r1", restaurant_name: "Jollof Junction", item_id: "jollof", name: "Party Jollof Rice",
        unit_price_kobo: 650_000, quantity: 2, selections: fish, selection_labels: ["Choose your protein: Fish"], notes: "Allergies: peanuts · less pepper" },
      expect.objectContaining({ item_id: "chapman", name: "Chapman", unit_price_kobo: 250_000, quantity: 1 }),
    ]);
    expect(notice()).toBe("");
  });

  it("says in the cart what is not sold any more", async () => {
    api.orders.reorderLines.mockResolvedValue(found({ lines: [{ item_id: "chapman", quantity: 1, selections: [], notes: null }], missing: ["Party Jollof Rice as you had it", "Puff puff", "Puff puff"] }));
    fireEvent.click(show());
    await waitFor(() => expect(push).toHaveBeenCalledWith("/cart"));
    expect(notice()).toBe("Not sold any more: Party Jollof Rice as you had it, Puff puff");
    expect(cart().map((i) => i.item_id)).toEqual(["chapman"]);
  });

  it("something that went off the menu just now is missing too", async () => {
    restaurant.mockResolvedValue({ ...menu, sections: [{ category: {}, items: menu.sections[0]!.items.slice(0, 1) }] });
    api.orders.reorderLines.mockResolvedValue(found({}));
    fireEvent.click(show());
    await waitFor(() => expect(push).toHaveBeenCalledWith("/cart"));
    expect(notice()).toBe("Not sold any more: Chapman");
    expect(cart().map((i) => i.item_id)).toEqual(["jollof"]);
  });

  it("what is in the cart already counts: going back and pressing it again orders nothing twice", async () => {
    const drink = { restaurant_id: "r1", restaurant_name: "Jollof Junction", item_id: "chapman", name: "Chapman", unit_price_kobo: 250_000, selections: [], selection_labels: [] };
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify({ items: [{ ...drink, key: "r1/chapman##", quantity: 3 }] }));
    api.orders.reorderLines.mockResolvedValue(found({}));
    for (let time = 1; time <= 2; time++) {
      fireEvent.click(show());
      await waitFor(() => expect(push).toHaveBeenCalledTimes(time));
      expect(cart().map((i) => [i.item_id, i.quantity])).toEqual([["chapman", 3], ["jollof", 2]]);
      cleanup();
    }
  });

  it("nothing left: says so and does not touch the cart", async () => {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify({ items: [{ key: "k", restaurant_id: "r2", restaurant_name: "Mama Put", item_id: "moimoi", name: "Moi Moi", unit_price_kobo: 1, quantity: 1, selections: [], selection_labels: [] }] }));
    api.orders.reorderLines.mockResolvedValue(found({ lines: [], missing: ["Chapman", "Party Jollof Rice"] }));
    fireEvent.click(show());
    expect((await screen.findByText(/Nothing of this order/)).parentElement!.textContent).toBe(
      "Nothing of this order is sold any more: Chapman, Party Jollof Rice. Your cart is as it was.");
    expect(screen.getByRole("link", { name: "See what Jollof Junction has" }).getAttribute("href")).toBe("/restaurants/r1");
    expect(push).not.toHaveBeenCalled();
    expect(restaurant).not.toHaveBeenCalled();
    expect(cart().map((i) => i.item_id)).toEqual(["moimoi"]);
  });

  it("says why it did not work, and can be tried again", async () => {
    api.orders.reorderLines.mockRejectedValueOnce(new ApiError(429, "rate_limited", "Too many tries. Please wait a moment."));
    fireEvent.click(show());
    expect(await screen.findByText("Too many tries. Please wait a moment.")).toBeTruthy();
    // The menu could not be read: nothing is in the cart yet, so trying again puts nothing into it twice.
    api.orders.reorderLines.mockResolvedValue(found({}));
    restaurant.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    fireEvent.click(screen.getByRole("button", { name: "Order again" }));
    expect(await screen.findByText("We couldn't reach Yummy Chops.")).toBeTruthy();
    expect(cart()).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Order again" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/cart"));
    expect(cart().map((i) => i.quantity)).toEqual([2, 1]);
  });
});
