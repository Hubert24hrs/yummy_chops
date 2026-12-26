import { formatDateTime, formatTime, type RestaurantCard } from "@gudmeal/api-client";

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
