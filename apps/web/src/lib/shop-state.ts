import { formatDateTime, formatTime, type Fulfillment, type RestaurantCard } from "@gudmeal/api-client";

// Without "use client": a shop's page asks this while the server draws it, too.

type ShopState = Pick<RestaurantCard, "is_open" | "is_accepting_orders"> & Partial<Pick<RestaurantCard, "paused_until" | "next_opening_at">>;

export const takesOrders = (shop: ShopState): boolean => shop.is_open && shop.is_accepting_orders;

/** Within a day the time alone says it: "8:00 AM". Later than that the day comes with it. */
const at = (iso: string): string => (Date.parse(iso) - Date.now() < 864e5 ? formatTime(iso) : formatDateTime(iso));

/** Why nobody can order there now, or null when they can. A shop that makes a pause is not closed, and is never called so. */
export function whyNoOrders(shop: ShopState): string | null {
  if (!shop.is_open) return shop.next_opening_at ? `Closed · opens ${at(shop.next_opening_at)}` : "Closed now";
  if (!shop.is_accepting_orders) return `Not taking orders right now${shop.paused_until ? `, back at ${at(shop.paused_until)}` : ""}`;
  return null;
}

/**
 * How an order from these shops can go: as it was chosen, or the only way that all of them have. `missing` says in the
 * server's words what is not possible. A shop that has not been read yet may do both.
 */
export function possibleWay(chosen: Fulfillment, shops: (Pick<RestaurantCard, "name" | "supports_delivery" | "supports_pickup"> | undefined)[]) {
  const missing: Partial<Record<Fulfillment, string>> = {};
  for (const shop of shops) {
    if (shop?.supports_delivery === false) missing.delivery ??= `${shop.name} does not offer delivery`;
    if (shop?.supports_pickup === false) missing.pickup ??= `${shop.name} does not offer pickup`;
  }
  const other = chosen === "delivery" ? "pickup" : "delivery";
  return { way: missing[chosen] && !missing[other] ? other : chosen, missing };
}
