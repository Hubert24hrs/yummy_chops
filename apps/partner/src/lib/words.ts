import type { OptionGroup } from "@gudmeal/api-client";

/** The types of an item, as the server knows them, and as a person does. */
export const KINDS = {
  main: "Main dish", combo: "Combo", side: "Side", snack: "Snack", drink: "Drink", dessert: "Dessert", extra: "Extra", product: "Product",
};

/** How the dashboard talks to each kind of business (ADR-0018): restaurants have a menu, shops have products. */
export function shopWords(vertical?: string) {
  const shop = Boolean(vertical) && vertical !== "food";
  return {
    shop,
    pharmacy: vertical === "pharmacy",
    title: shop ? "Products" : "Menu",
    list: shop ? "product list" : "menu",
    add: shop ? "Add product" : "Add item",
    newTitle: shop ? "New product" : "New menu item",
    available: shop ? "In stock" : "Available",
    soldOut: shop ? "Out of stock" : "Sold out",
    empty: shop ? "No products in this category yet." : "No items in this category yet.",
    unitHint: vertical === "market" ? "e.g. derica, half paint, bunch, 1 kg" : vertical === "pharmacy" ? "e.g. 12 tablets, 100 ml" : "e.g. 75 cl x 12, 500 g",
    kinds: shop ? (["product", "combo"] as const) : (Object.keys(KINDS) as (keyof typeof KINDS)[]),
    // What the server does with it: services/discover.py and domain/meal_planner.py. The products of a shop are in neither.
    kindHint: shop ? undefined : "Our assistant Yummy builds meals from main dishes and combos. Drinks and extras are not shown on Discover.",
  };
}

/** How many choices of an option group a customer takes. */
export function howMany({ min_select: min, max_select: max }: Pick<OptionGroup, "min_select" | "max_select">): string {
  if (min === max) return `choose ${min}`;
  if (min > 0) return `choose ${min} to ${max}`;
  return max === 1 ? "choose 1 or none" : `choose up to ${max} or none`;
}
