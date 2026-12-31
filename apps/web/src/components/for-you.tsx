"use client";

import type { RestaurantCard } from "@gudmeal/api-client";
import { Skeleton } from "@gudmeal/ui";
import { useQueries } from "@tanstack/react-query";
import Link from "next/link";
import { publicApi } from "@/lib/api";
import { KINDS, forYou } from "@/lib/for-you";
import { CITY_NAMES, useLocation } from "@/lib/location";
import { BrandTile } from "./storefront";

/** "These are for you": shops of every kind near the chosen address. Only the browser knows that one, so the page comes with the
 * best of Lagos (`first`): they stay until the answer is there, and never show to somebody in another city. */
export function ForYou({ first }: { first: RestaurantCard[] }) {
  const { area, near } = useLocation();
  const kinds = useQueries({
    queries: KINDS.map(([vertical, limit]) => ({
      queryKey: ["for-you", vertical, area.name, near],
      queryFn: () => publicApi.catalog.restaurants({ ...near, city: area.city, vertical, limit }),
    })),
  });
  const food = kinds[0]!;
  const asking = kinds.some((kind) => kind.isPending);
  const shops = !asking && food.data ? forYou(kinds.map((kind) => kind.data)) : area.city === "lagos" && first.length ? first : null;
  if (!shops && asking) {
    return <div className="flex gap-3 overflow-hidden pb-2">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="size-[104px] shrink-0 rounded-2xl" />)}</div>;
  }
  return shops?.length ? (
    <div className="-mx-4 flex gap-3 overflow-x-auto px-4 pb-2 [scrollbar-width:none]">{shops.map((shop) => <BrandTile key={shop.id} card={shop} />)}</div>
  ) : (
    <p className="rounded-lg border border-dashed border-border p-6 text-sm text-muted">
      {shops
        ? `We are adding our first partners in ${CITY_NAMES[area.city]}. Please check back soon.`
        : <>Stores are loading slowly right now. <Link href="/food" className="text-primary underline">Order Food</Link>.</>}
    </p>
  );
}
