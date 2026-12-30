import type { MerchantVertical, RestaurantCard } from "@gudmeal/api-client";
import { whyNoOrders } from "./shop-state";

// Without "use client": the server makes the first list with this, the browser the one for the chosen address.

/** How many of each kind the home page shows: one of each newer kind, so that people find them. */
export const KINDS: [vertical: MerchantVertical, most: number][] = [["food", 6], ["pharmacy", 1], ["grocery", 1], ["market", 1], ["beauty", 3]];

/** `lists`: the shops of each of the `KINDS`. Featured ones come first; what takes no orders now shows only when nothing else is there. */
export function forYou(lists: (RestaurantCard[] | null | undefined)[]): RestaurantCard[] {
  const all = lists.flatMap((shops, kind) => (shops ?? []).slice(0, KINDS[kind]![1]));
  const open = all.filter((shop) => !whyNoOrders(shop));
  return (open.length ? open : all).sort((a, b) => Number(b.is_featured) - Number(a.is_featured));
}
