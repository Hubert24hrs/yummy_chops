"use client";

import type { MerchantVertical } from "@gudmeal/api-client";
import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "next/navigation";
import { useDeferredValue, useEffect, useRef, useState } from "react";
import { publicApi } from "./api";
import { useLocation } from "./location";

type ShopQuery = NonNullable<Parameters<typeof publicApi.catalog.restaurants>[0]>;

/** The orders of a list of shops, by the names that the server has for them. */
export const SORTS: Record<string, string> = {
  recommended: "Recommended", eta: "Soonest", distance: "Nearest", rating: "Best rated", delivery_fee: "Lowest delivery fee",
};

/** What can be switched on, with what it asks the server for. `name` and `value` are how it stands in the address of the page. */
export const CHIPS: { name: string; value: string; label: string; ask: ShopQuery }[] = [
  { name: "open", value: "now", label: "Open now", ask: { open_now: true } },
  { name: "pickup", value: "yes", label: "Pickup", ask: { pickup: true } },
  { name: "rating", value: "4", label: "Rating 4+", ask: { min_rating: 4 } },
  { name: "minutes", value: "30", label: "Up to 30 min", ask: { max_minutes: 30 } },
  { name: "km", value: "5", label: "Up to 5 km", ask: { max_km: 5 } },
];

/** Several of them can be on together. Shops choose from four levels: the last chip has the "higher" and the "top" prices. */
export const PRICES: { value: string; label: string; words: string; levels: string[] }[] = [
  { value: "1", label: "₦", words: "low prices", levels: ["1"] },
  { value: "2", label: "₦₦", words: "average prices", levels: ["2"] },
  { value: "3", label: "₦₦₦", words: "higher prices", levels: ["3", "4"] },
];

/** What leaves shops out. The order of the list, the map and the search text do not count: they have their own way back. */
const FILTERS = ["category", "cuisine", "price", ...CHIPS.map((c) => c.name)];

/**
 * Changes the address of the page without loading anything (Next.js follows it, see its "Native History API"). It starts
 * from the address itself: a second quick press comes before the page was drawn again after the first one.
 */
function changeAddress(edit: (params: URLSearchParams) => void) {
  const params = new URLSearchParams(window.location.search);
  edit(params);
  const query = params.toString();
  window.history.replaceState(null, "", query ? `?${query}` : window.location.pathname);
}

/**
 * How a list of shops is filtered and sorted. It lives in the address of the page, so it is still there after a look at a
 * shop, and in a link that somebody sends. What the address has that this page does not know is ignored.
 */
export function useShopFilters() {
  const params = useSearchParams();
  const has = (name: string, value: string) => params.getAll(name).includes(value);
  const levels = PRICES.filter((p) => has("price", p.value)).flatMap((p) => p.levels);
  const category = params.get("category") || undefined;
  const cuisine = params.get("cuisine") || undefined;
  const sort = Object.keys(SORTS).find((name) => name === params.get("sort")) ?? "recommended";
  const ask: ShopQuery = Object.assign({}, ...CHIPS.filter((c) => has(c.name, c.value)).map((c) => c.ask));
  if (category) ask.category = category;
  if (cuisine) ask.cuisine = cuisine;
  if (levels.length > 0) ask.price_level = levels;
  return {
    /** Something leaves shops out. */
    filtered: Object.keys(ask).length > 0,
    /** What the server is asked for. */
    ask: (sort === "recommended" ? ask : { ...ask, sort }) as ShopQuery,
    category, cuisine, sort, has,
    onMap: params.get("view") === "map",
    /** One value for this name, or none (null). */
    set: (name: string, value: string | null) => changeAddress((p) => (value ? p.set(name, value) : p.delete(name))),
    toggle: (name: string, value: string) => changeAddress((p) => {
      const others = p.getAll(name).filter((v) => v !== value);
      const wasOn = others.length < p.getAll(name).length;
      p.delete(name);
      for (const v of wasOn ? others : [...others, value]) p.append(name, v);
    }),
    clear: () => changeAddress((p) => FILTERS.forEach((name) => p.delete(name))),
  };
}

/** What is typed into the search box of a list, and the words to look for (two letters at least). They stay in the address too. */
export function useSearchBox(): { text: string; words: string; type: (text: string) => void } {
  const params = useSearchParams();
  const [text, setText] = useState(params.get("q") ?? "");
  const written = useRef(text.trim());
  // A link to the same page, or the way back, brings another address: that one counts. The address itself is asked, because
  // `params` comes a moment later than what is being typed.
  useEffect(() => {
    const q = new URLSearchParams(window.location.search).get("q") ?? "";
    if (q === written.current) return;
    written.current = q;
    setText(q);
  }, [params]);
  const words = useDeferredValue(text.trim());
  return {
    text, words: words.length >= 2 ? words : "",
    type: (typed) => {
      setText(typed);
      written.current = typed.trim();
      changeAddress((p) => (typed.trim() ? p.set("q", typed.trim()) : p.delete("q")));
    },
  };
}

/** The shops of a service near the chosen address. */
export function useShops(vertical: MerchantVertical, ask: ShopQuery = {}) {
  const { area, near } = useLocation();
  return useQuery({
    queryKey: ["merchants", vertical, area.name, near, ask],
    queryFn: () => publicApi.catalog.restaurants({ ...near, city: area.city, vertical, limit: 100, ...ask }),
    refetchOnWindowFocus: true, // a shop may have opened, or made a pause, in the meantime
  });
}
