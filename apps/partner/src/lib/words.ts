const KINDS = ["main", "combo", "side", "snack", "drink", "dessert", "extra", "product"] as const;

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
    kinds: shop ? (["product", "combo"] as const) : KINDS,
  };
}
