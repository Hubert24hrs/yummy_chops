"use client";

import type { ApiError, CartLine, MenuItem, OptionSelection, RestaurantDetail } from "@gudmeal/api-client";
import { createContext, useCallback, useContext, useEffect, useMemo, useReducer, useState, type ReactNode } from "react";

/**
 * One cart holds items from any number of shops (food, pharmacy, beauty, groceries...); each item keeps its shop.
 * At checkout there is one order per shop and one payment for all of them. Prices here are for display only — the
 * server quote is authoritative.
 */
export interface CartItem {
  key: string;
  restaurant_id: string;
  restaurant_name: string;
  item_id: string;
  name: string;
  unit_price_kobo: number;
  quantity: number;
  selections: OptionSelection[];
  selection_labels: string[];
  notes?: string;
}

/** What a page hands to `add`: the shop comes as its own arguments. */
export type NewCartItem = Omit<CartItem, "restaurant_id" | "restaurant_name">;

export interface CartState {
  items: CartItem[];
}

/** The items of one shop in the cart, in the order they were added. */
export interface CartShop {
  restaurant_id: string;
  restaurant_name: string;
  items: CartItem[];
  subtotal_kobo: number;
  count: number;
}

type Action =
  | { type: "add"; restaurant_id: string; restaurant_name: string; item: NewCartItem }
  | { type: "quantity"; key: string; quantity: number }
  | { type: "remove"; key: string }
  | { type: "clear" }
  | { type: "hydrate"; state: CartState };

const EMPTY: CartState = { items: [] };
export const STORAGE_KEY = "gudmeal.cart.v2";
/** The cart of one shop that older versions of the website saved. */
export const LEGACY_STORAGE_KEY = "gudmeal.cart.v1";
const MAX_QUANTITY = 50;

/** A line's identity: the same product with the same choices and note from the same shop is one line. */
export function cartKey(restaurantId: string, itemId: string, selections: OptionSelection[], notes?: string): string {
  const sel = selections.map((s) => `${s.group_id}:${[...s.choice_ids].sort().join(",")}`).sort().join("|");
  return `${restaurantId}/${itemId}#${sel}#${notes ?? ""}`;
}

function isItem(x: unknown): x is CartItem {
  const i = x as CartItem;
  return Boolean(i) && typeof i.item_id === "string" && typeof i.restaurant_id === "string" && typeof i.quantity === "number"
    && i.quantity > 0 && typeof i.unit_price_kobo === "number";
}

/**
 * A saved cart in today's shape. A cart saved by the one-shop website (v1: the shop on the cart, not on the items)
 * becomes items of that shop, so nobody loses what they had put aside.
 */
export function migrateCart(raw: unknown): CartState {
  if (!raw || typeof raw !== "object") return EMPTY;
  const saved = raw as { restaurant_id?: string | null; restaurant_name?: string | null; items?: unknown };
  if (!Array.isArray(saved.items)) return EMPTY;
  const items = saved.items.map((x) => {
    const i = x as Partial<CartItem>;
    if (typeof i?.restaurant_id === "string") return i;
    if (!saved.restaurant_id || typeof i?.item_id !== "string") return null;
    return {
      ...i, restaurant_id: saved.restaurant_id, restaurant_name: saved.restaurant_name ?? "",
      key: cartKey(saved.restaurant_id, i.item_id, i.selections ?? [], i.notes),
      selections: i.selections ?? [], selection_labels: i.selection_labels ?? [],
    };
  }).filter(isItem);
  return { items };
}

export function cartReducer(state: CartState, action: Action): CartState {
  switch (action.type) {
    case "hydrate":
      return action.state;
    case "clear":
      return EMPTY;
    case "add": {
      // Adding never replaces the cart: a product from another shop joins it.
      const item: CartItem = { ...action.item, restaurant_id: action.restaurant_id, restaurant_name: action.restaurant_name };
      const existing = state.items.find((i) => i.key === item.key);
      const items = existing
        ? state.items.map((i) => (i.key === item.key ? { ...i, quantity: Math.min(MAX_QUANTITY, i.quantity + item.quantity) } : i))
        : [...state.items, item];
      return { items };
    }
    case "quantity": {
      const items = state.items
        .map((i) => (i.key === action.key ? { ...i, quantity: Math.max(0, Math.min(MAX_QUANTITY, action.quantity)) } : i))
        .filter((i) => i.quantity > 0);
      return { items };
    }
    case "remove":
      return { items: state.items.filter((i) => i.key !== action.key) };
  }
}

export function subtotal(items: CartItem[]): number {
  return items.reduce((sum, i) => sum + i.unit_price_kobo * i.quantity, 0);
}

/** The cart grouped by shop, shops in the order their first item was added. */
export function cartShops(state: CartState): CartShop[] {
  const shops = new Map<string, CartShop>();
  for (const item of state.items) {
    let shop = shops.get(item.restaurant_id);
    if (!shop) {
      shop = { restaurant_id: item.restaurant_id, restaurant_name: item.restaurant_name, items: [], subtotal_kobo: 0, count: 0 };
      shops.set(item.restaurant_id, shop);
    }
    shop.items.push(item);
    shop.subtotal_kobo += item.unit_price_kobo * item.quantity;
    shop.count += item.quantity;
  }
  return [...shops.values()];
}

/**
 * How many of a thing may still go into this cart. Shops that count tell us when there are only a few left ("Only 3 left"),
 * and that counts for all its lines together, whatever was chosen for them. `except`: the line that is being changed.
 */
export function roomFor(cart: CartState, restaurantId: string, item: Pick<MenuItem, "id" | "stock_left"> | undefined, except?: string): number {
  const left = item?.stock_left ?? null;
  if (left === null) return Infinity;
  const taken = cart.items.filter((l) => l.restaurant_id === restaurantId && l.item_id === item!.id && l.key !== except);
  return Math.max(0, left - taken.reduce((n, l) => n + l.quantity, 0));
}

/**
 * Why a line can't be ordered as it is, by the shop's menu. Null when nothing is wrong with it, or while the menu is not
 * there. It is only a mark in the cart: whether something is sold is up to the server, when it is ordered. `cart`: its other
 * lines of the same thing need some of what is left, too.
 */
export function lineProblem(line: CartItem, menu: RestaurantDetail | undefined, cart: CartState = { items: [line] }): string | null {
  if (!menu) return null;
  const item = menu.sections.flatMap((s) => s.items).find((i) => i.id === line.item_id);
  if (!item) return "Not sold any more";
  if (!item.is_available) return "Sold out";
  if (line.quantity > roomFor(cart, line.restaurant_id, item, line.key)) return `Only ${item.stock_left} left`;
  const there = line.selections.every((s) => s.choice_ids.every((id) => menu.option_groups[s.group_id]?.choices.some((c) => c.id === id && c.is_available)));
  return there ? null : "What you chose for it is sold out";
}

/**
 * The lines that the server means when something can't be ordered any more: it names them by an id or only by their names.
 * Without either, the shop itself takes no orders now, and its name is in the message.
 */
export function linesMeant(problem: ApiError, shops: CartShop[]): string[] {
  const { items, item_id, group_id, choice_id } = problem.details as { items?: string[]; item_id?: string; group_id?: string; choice_id?: string };
  const means = (i: CartItem) => i.item_id === item_id || Boolean(items?.includes(i.name))
    || i.selections.some((s) => s.group_id === group_id || s.choice_ids.some((id) => id === choice_id));
  const all = shops.flatMap((s) => s.items);
  const meant = all.filter(means);
  return (meant.length > 0 ? meant : all.filter((i) => problem.message.includes(i.restaurant_name))).map((i) => i.key);
}

/** A line of an old order as an item for the cart, with today's name and price. Null when the menu doesn't have it. */
export function cartItemFrom(line: CartLine, menu: RestaurantDetail): NewCartItem | null {
  const item = menu.sections.flatMap((s) => s.items).find((i) => i.id === line.item_id);
  if (!item) return null;
  const chosen = line.selections.flatMap((s) => {
    const group = menu.option_groups[s.group_id];
    return s.choice_ids.map((id) => ({ group: group?.name, choice: group?.choices.find((c) => c.id === id) }));
  });
  if (chosen.some((c) => !c.choice)) return null;
  const notes = line.notes ?? undefined;
  return {
    key: cartKey(menu.restaurant.id, line.item_id, line.selections, notes), item_id: line.item_id, name: item.name,
    unit_price_kobo: chosen.reduce((sum, c) => sum + c.choice!.price_delta_kobo, item.price_kobo), quantity: line.quantity,
    selections: line.selections, selection_labels: chosen.map((c) => `${c.group}: ${c.choice!.name}`), notes,
  };
}

export function toCartLines(items: CartItem[]): CartLine[] {
  return items.map((i) => ({ item_id: i.item_id, quantity: i.quantity, selections: i.selections, notes: i.notes || null }));
}

/** A line's note holds at most 200 characters (API); the allergy note leaves room for "Allergies: ". */
export const ALLERGIES_MAX = 180;

/** What was said about allergies with one of these lines, as `withAllergies` wrote it. */
export function allergiesSaid(lines: CartLine[]): string {
  return lines.map((l) => /^Allergies: (.+?)(?: · |$)/.exec(l.notes ?? "")?.[1]).find(Boolean) ?? "";
}

/**
 * The allergy note rides on one line of each shop, so every shop sees it with the order: the first one that has room for it
 * and for the customer's own note about that line. When none has, it goes on the first and comes first there: a note holds
 * 200 characters, and what is cut must never be the allergy.
 */
export function withAllergies(lines: CartLine[], allergies: string): CartLine[] {
  const note = allergies.trim();
  if (!note || !lines.length) return lines;
  const told = `Allergies: ${note}`;
  if (lines.some((l) => l.notes === told || l.notes?.startsWith(`${told} · `))) return lines; // it came back with "Order again"
  const both = lines.map((l) => (l.notes ? `${told} · ${l.notes}` : told));
  const at = Math.max(0, both.findIndex((text) => text.length <= 200));
  return lines.map((l, i) => (i === at ? { ...l, notes: both[i]!.slice(0, 200) } : l));
}

/**
 * Something to read in the cart: what "Order again" left out, or why the shop can't make the order. `keys`: the lines that
 * it is about. It is not saved, and it goes when those lines were changed or the cart is empty.
 */
export interface CartNotice { text: string; keys: string[] }

interface CartContextValue {
  cart: CartState;
  shops: CartShop[];
  count: number;
  subtotalKobo: number;
  /** False until the saved cart has been read: pages wait for it instead of flashing "Your cart is empty". */
  ready: boolean;
  add: (restaurantId: string, restaurantName: string, item: NewCartItem) => void;
  setQuantity: (key: string, quantity: number) => void;
  remove: (key: string) => void;
  clear: () => void;
  notice: CartNotice | null;
  tell: (notice: CartNotice | null) => void;
}

const CartContext = createContext<CartContextValue | null>(null);

function readSaved(): CartState | null {
  const raw = window.localStorage.getItem(STORAGE_KEY);
  if (raw) return migrateCart(JSON.parse(raw));
  const legacy = window.localStorage.getItem(LEGACY_STORAGE_KEY);
  if (!legacy) return null;
  const migrated = migrateCart(JSON.parse(legacy));
  window.localStorage.setItem(STORAGE_KEY, JSON.stringify(migrated));
  window.localStorage.removeItem(LEGACY_STORAGE_KEY);
  return migrated;
}

export function CartProvider({ children }: { children: ReactNode }) {
  const [cart, dispatch] = useReducer(cartReducer, EMPTY);
  // Persist only after the saved cart has been loaded; otherwise the first (empty) render would overwrite it.
  const [hydrated, setHydrated] = useState(false);
  const [notice, tell] = useState<CartNotice | null>(null);

  useEffect(() => {
    try {
      const saved = readSaved();
      if (saved) dispatch({ type: "hydrate", state: saved });
    } catch {
      /* storage unavailable or unreadable — start empty */
    }
    setHydrated(true);
  }, []);

  useEffect(() => {
    if (!hydrated) return;
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(cart));
    } catch {
      /* ignore */
    }
  }, [cart, hydrated]);

  useEffect(() => { if (cart.items.length === 0) tell(null); }, [cart]);

  const add = useCallback((rid: string, name: string, item: NewCartItem) => dispatch({ type: "add", restaurant_id: rid, restaurant_name: name, item }), []);
  /** The customer did something about this line. */
  const seenTo = useCallback((key: string) => tell((n) => {
    if (!n?.keys.includes(key)) return n;
    return n.keys.length > 1 ? { ...n, keys: n.keys.filter((k) => k !== key) } : null;
  }), []);
  const setQuantity = useCallback((key: string, quantity: number) => { dispatch({ type: "quantity", key, quantity }); seenTo(key); }, [seenTo]);
  const remove = useCallback((key: string) => { dispatch({ type: "remove", key }); seenTo(key); }, [seenTo]);
  const clear = useCallback(() => {
    // Write synchronously: checkout clears the cart right before redirecting to the payment page.
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(EMPTY));
    } catch {
      /* ignore */
    }
    dispatch({ type: "clear" });
  }, []);

  const value = useMemo(() => ({
    cart, add, setQuantity, remove, clear, notice, tell, ready: hydrated,
    shops: cartShops(cart),
    count: cart.items.reduce((n, i) => n + i.quantity, 0),
    subtotalKobo: subtotal(cart.items),
  }), [cart, add, setQuantity, remove, clear, notice, hydrated]);

  return <CartContext.Provider value={value}>{children}</CartContext.Provider>;
}

export function useCart(): CartContextValue {
  const ctx = useContext(CartContext);
  if (!ctx) throw new Error("useCart must be used inside CartProvider");
  return ctx;
}
