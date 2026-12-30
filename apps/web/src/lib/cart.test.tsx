import type { CartLine, MenuItem, OptionGroup, RestaurantDetail } from "@gudmeal/api-client";
import { act, fireEvent, render, renderHook, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { validateSelections } from "@/components/item-dialog";
import {
  CartProvider, cartItemFrom, cartKey, cartReducer, cartShops, lineProblem, migrateCart, subtotal, toCartLines, useCart, withAllergies, type CartItem, type CartState,
} from "./cart";

const EMPTY: CartState = { items: [] };
const sel = [{ group_id: "p", choice_ids: ["chicken"] }];
const jollof = (qty = 1) => ({
  key: cartKey("r1", "jj", sel), item_id: "jj", name: "Jollof", unit_price_kobo: 550_000,
  quantity: qty, selections: sel, selection_labels: ["Protein: Chicken"],
});
const paracetamol = (qty = 1) => ({
  key: cartKey("p1", "para", []), item_id: "para", name: "Paracetamol", unit_price_kobo: 80_000,
  quantity: qty, selections: [], selection_labels: [],
});

describe("cart reducer", () => {
  it("merges identical lines and sums the subtotal", () => {
    let s = cartReducer(EMPTY, { type: "add", restaurant_id: "r1", restaurant_name: "R1", item: jollof(1) });
    s = cartReducer(s, { type: "add", restaurant_id: "r1", restaurant_name: "R1", item: jollof(2) });
    expect(s.items).toHaveLength(1);
    expect(s.items[0]!.quantity).toBe(3);
    expect(s.items[0]!.restaurant_id).toBe("r1");
    expect(subtotal(s.items)).toBe(1_650_000);
    expect(toCartLines(s.items)).toEqual([{ item_id: "jj", quantity: 3, selections: sel, notes: null }]);
  });

  it("keeps items from several shops in one cart, grouped by shop in the order they were first added", () => {
    let s = cartReducer(EMPTY, { type: "add", restaurant_id: "r1", restaurant_name: "Jollof Hub", item: jollof() });
    s = cartReducer(s, { type: "add", restaurant_id: "p1", restaurant_name: "MedPlus", item: paracetamol(2) });
    s = cartReducer(s, { type: "add", restaurant_id: "r1", restaurant_name: "Jollof Hub", item: { ...jollof(), key: cartKey("r1", "plantain", []), item_id: "plantain", name: "Plantain" } });
    expect(s.items).toHaveLength(3);
    const shops = cartShops(s);
    expect(shops.map((sh) => sh.restaurant_name)).toEqual(["Jollof Hub", "MedPlus"]);
    expect(shops[0]!.items.map((i) => i.name)).toEqual(["Jollof", "Plantain"]);
    expect(shops[1]).toMatchObject({ restaurant_id: "p1", count: 2, subtotal_kobo: 160_000 });
  });

  it("the same product from two shops is two lines", () => {
    expect(cartKey("r1", "water", [])).not.toBe(cartKey("r2", "water", []));
  });

  it("removes a line, and lines at zero", () => {
    let s = cartReducer(EMPTY, { type: "add", restaurant_id: "r1", restaurant_name: "R1", item: jollof() });
    s = cartReducer(s, { type: "add", restaurant_id: "p1", restaurant_name: "P1", item: paracetamol() });
    s = cartReducer(s, { type: "remove", key: jollof().key });
    expect(cartShops(s).map((sh) => sh.restaurant_id)).toEqual(["p1"]);
    s = cartReducer(s, { type: "quantity", key: paracetamol().key, quantity: 0 });
    expect(s).toEqual(EMPTY);
  });

  it("selection order does not change the line key", () => {
    expect(cartKey("r", "x", [{ group_id: "a", choice_ids: ["2", "1"] }])).toBe(cartKey("r", "x", [{ group_id: "a", choice_ids: ["1", "2"] }]));
  });

  it("turns a saved one-shop cart (v1) into items of that shop", () => {
    const v1 = { restaurant_id: "r1", restaurant_name: "R1", items: [{ ...jollof(2), key: "jj#p:chicken#" }] };
    const migrated = migrateCart(v1);
    expect(migrated.items).toEqual([{ ...jollof(2), restaurant_id: "r1", restaurant_name: "R1" }]);
    expect(migrateCart(null)).toEqual(EMPTY);
    expect(migrateCart({ items: [{ nonsense: true }] })).toEqual(EMPTY);
  });
});

describe("a line and the shop's menu", () => {
  const choices = (over: object = {}) => [{ id: "chicken", name: "Chicken", price_delta_kobo: 0, is_available: true }, { id: "beef", name: "Beef", price_delta_kobo: 50_000, is_available: true, ...over }];
  const menu = (item: object = {}, group: object[] = choices()) => ({
    restaurant: { id: "r1", name: "R1" }, option_groups: { p: { id: "p", name: "Protein", choices: group } },
    sections: [{ category: {}, items: [{ id: "jj", name: "Jollof", price_kobo: 560_000, is_available: true, ...item }] }],
  }) as unknown as RestaurantDetail;
  const line: CartItem = { ...jollof(3), restaurant_id: "r1", restaurant_name: "R1", selections: [{ group_id: "p", choice_ids: ["beef"] }] };

  it("says why it can't be ordered as it is, and nothing while the menu is not there", () => {
    expect(lineProblem(line, menu())).toBeNull();
    expect(lineProblem(line, undefined)).toBeNull();
    expect(lineProblem({ ...line, item_id: "gone" }, menu())).toBe("Not sold any more");
    expect(lineProblem(line, menu({ is_available: false }))).toBe("Sold out");
    expect(lineProblem(line, menu({ stock_left: 2 }))).toBe("Only 2 left");
    expect(lineProblem(line, menu({ stock_left: 3 }))).toBeNull();
    expect(lineProblem(line, menu({ stock_left: null }))).toBeNull();
    expect(lineProblem(line, menu({}, choices({ is_available: false })))).toBe("What you chose for it is sold out");
    expect(lineProblem(line, menu({}, []))).toBe("What you chose for it is sold out");
  });

  it("an old order's line comes back with today's name and price, or not at all", () => {
    const old: CartLine = { item_id: "jj", quantity: 2, selections: [{ group_id: "p", choice_ids: ["beef"] }], notes: "less pepper" };
    expect(cartItemFrom(old, menu())).toEqual({
      key: "r1/jj#p:beef#less pepper", item_id: "jj", name: "Jollof", unit_price_kobo: 610_000, quantity: 2,
      selections: old.selections, selection_labels: ["Protein: Beef"], notes: "less pepper",
    });
    expect(cartItemFrom({ ...old, item_id: "gone" }, menu())).toBeNull();
    expect(cartItemFrom(old, menu({}, []))).toBeNull();
  });
});

describe("withAllergies", () => {
  const lines = (notes: string | null): CartLine[] => [{ item_id: "jj", quantity: 1, selections: [], notes }];
  it("does not say the same allergy twice when it came back with an old order", () => {
    expect(withAllergies(lines("Allergies: egg · less pepper"), "egg")[0]!.notes).toBe("Allergies: egg · less pepper");
    expect(withAllergies(lines("Allergies: egg"), " egg ")[0]!.notes).toBe("Allergies: egg");
  });
  it("does not cut what they wrote about a dish when another line has room for the allergy", () => {
    const long = "x".repeat(195);
    const two = [...lines(long), ...lines("soft please")];
    expect(withAllergies(two, "egg").map((l) => l.notes)).toEqual([long, "Allergies: egg · soft please"]);
    expect(withAllergies(withAllergies(two, "egg"), "egg").map((l) => l.notes)).toEqual([long, "Allergies: egg · soft please"]); // once
    const [only] = withAllergies(lines(long), "egg"); // no room anywhere: the allergy comes first
    expect(only!.notes).toHaveLength(200);
    expect(only!.notes!.startsWith("Allergies: egg · xxx")).toBe(true);
  });
  it("never takes another allergy for this one", () => {
    expect(withAllergies(lines("Allergies: eggplant"), "egg")[0]!.notes).toBe("Allergies: egg · Allergies: eggplant");
    expect(withAllergies(lines("Allergies: milk"), "egg")[0]!.notes).toBe("Allergies: egg · Allergies: milk");
  });
});

describe("option validation mirrors the API", () => {
  const group: OptionGroup = { id: "p", restaurant_id: "r1", name: "Protein", min_select: 1, max_select: 1,
    choices: [{ id: "chicken", name: "Chicken", price_delta_kobo: 0, is_available: true }] };
  const item = { option_group_ids: ["p"] } as MenuItem;
  it("requires mandatory choices", () => {
    expect(validateSelections(item, { p: group }, {})).toMatch(/Choose 1/);
    expect(validateSelections(item, { p: group }, { p: ["chicken"] })).toBeNull();
  });
});

function Harness() {
  const { count, add } = useCart();
  return <button onClick={() => add("r1", "R1", jollof())}>items: {count}</button>;
}

describe("the message in the cart", () => {
  it("goes once every line it is about was changed, and with an empty cart", () => {
    const { result, unmount } = renderHook(() => useCart(), { wrapper: CartProvider });
    act(() => {
      result.current.add("r1", "R1", jollof(2));
      result.current.add("p1", "P1", paracetamol(1));
      result.current.tell({ text: "Sold out", keys: [jollof().key, paracetamol().key] });
    });
    act(() => result.current.setQuantity(jollof().key, 1));
    expect(result.current.notice).toEqual({ text: "Sold out", keys: [paracetamol().key] });
    act(() => result.current.remove(paracetamol().key));
    expect(result.current.notice).toBeNull();

    act(() => result.current.tell({ text: "Not sold any more: Chapman", keys: [] }));
    act(() => result.current.setQuantity(jollof().key, 2));
    expect(result.current.notice?.text).toBe("Not sold any more: Chapman"); // about nothing that is in the cart: read, then closed
    act(() => result.current.clear());
    expect(result.current.notice).toBeNull();
    unmount();
    window.localStorage.clear();
  });
});

describe("CartProvider", () => {
  it("keeps a saved cart across reloads (StrictMode double effects)", async () => {
    const { StrictMode } = await import("react");
    window.localStorage.setItem("gudmeal.cart.v2", JSON.stringify({ items: [{ ...jollof(2), restaurant_id: "r1", restaurant_name: "R1" }] }));
    const { unmount } = render(<StrictMode><CartProvider><Harness /></CartProvider></StrictMode>);
    expect(await screen.findByText("items: 2")).toBeTruthy();
    expect(JSON.parse(window.localStorage.getItem("gudmeal.cart.v2")!).items).toHaveLength(1);
    unmount();
    window.localStorage.clear();
  });

  it("moves a cart saved by the one-shop website to the new storage, so nothing is lost", async () => {
    window.localStorage.setItem("gudmeal.cart.v1", JSON.stringify({ restaurant_id: "r1", restaurant_name: "R1", items: [{ ...jollof(2), key: "old" }] }));
    const { unmount } = render(<CartProvider><Harness /></CartProvider>);
    expect(await screen.findByText("items: 2")).toBeTruthy();
    expect(window.localStorage.getItem("gudmeal.cart.v1")).toBeNull();
    expect(JSON.parse(window.localStorage.getItem("gudmeal.cart.v2")!).items[0]).toMatchObject({ restaurant_id: "r1", restaurant_name: "R1", key: jollof().key });
    // Adding the same dish again joins the migrated line.
    fireEvent.click(screen.getByRole("button"));
    expect(screen.getByRole("button").textContent).toBe("items: 3");
    unmount();
    window.localStorage.clear();
  });

  it("persists to localStorage", () => {
    render(<CartProvider><Harness /></CartProvider>);
    fireEvent.click(screen.getByRole("button"));
    expect(screen.getByRole("button").textContent).toBe("items: 1");
    expect(JSON.parse(window.localStorage.getItem("gudmeal.cart.v2")!).items).toHaveLength(1);
  });
});
