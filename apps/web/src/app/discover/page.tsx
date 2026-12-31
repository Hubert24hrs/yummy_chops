"use client";

import type { RestaurantCard } from "@gudmeal/api-client";
import { ErrorState, Skeleton } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { Bike, Search, ShoppingBag, ThumbsUp } from "lucide-react";
import Link from "next/link";
import { Suspense } from "react";
import { DishFeed } from "@/components/dish-feed";
import { OfferTag } from "@/components/offer";
import { SearchHit } from "@/components/search-hit";
import { deliveryLabel, EmptyBlock, MerchantArt, SectionTitle } from "@/components/storefront";
import { publicApi } from "@/lib/api";
import { CITY_NAMES, useLocation } from "@/lib/location";
import { ratingPercent } from "@/lib/ratings";
import { serviceCopy } from "@/lib/services";
import { useSearchBox } from "@/lib/shop-filters";
import { takesOrders, whyNoOrders } from "@/lib/shop-state";

function DemandRow({ card }: { card: RestaurantCard }) {
  const fee = deliveryLabel(card);
  const promo = card.promotions?.[0];
  const closed = whyNoOrders(card);
  return (
    <Link href={`/restaurants/${card.id}`} className="flex items-center gap-4 rounded-2xl border border-border bg-surface p-3.5 shadow-card hover:border-primary">
      <MerchantArt card={card} compact className="size-[72px] shrink-0 rounded-xl" />
      <div className="min-w-0 flex-1">
        <p className="line-clamp-2 break-words text-lg font-extrabold leading-snug">{card.name}</p>
        <p className="flex flex-wrap items-center gap-x-2 text-sm text-muted">
          {card.rating > 0 && <ThumbsUp className="size-4 text-secondary" aria-hidden="true" />} {ratingPercent(card.rating)}
          {fee && <span className="flex items-center gap-1">· <Bike className="size-4" aria-hidden="true" /> {fee}</span>}
        </p>
        {closed && <p className="mt-1 text-sm font-semibold">{closed}</p>}
        {promo && <div className="mt-1.5"><OfferTag offer={promo} /></div>}
        {card.vertical !== "food" && <p className="mt-1 text-xs font-bold text-secondary">{serviceCopy(card.vertical).title}</p>}
      </div>
    </Link>
  );
}

/** The shops that people order from most, in every service. Those that take orders now come first. */
function MostInDemand() {
  const { area, near } = useLocation();
  const shops = useQuery({
    queryKey: ["demand", "all", area.name, near],
    queryFn: () => publicApi.catalog.restaurants({ ...near, city: area.city, sort: "rating", vertical: "all", limit: 100 }),
  });
  const known = (s: RestaurantCard) => s.rating * Math.min(s.rating_count, 2000);
  const demand = [...(shops.data ?? [])].sort((a, b) => Number(takesOrders(b)) - Number(takesOrders(a)) || known(b) - known(a)).slice(0, 12);
  return (
    <>
      <SectionTitle>Most in demand</SectionTitle>
      <p className="-mt-2 mb-4 text-muted">Where everyone’s ordering</p>
      {shops.isPending ? <Skeleton className="h-40" /> : !shops.data ? (
        <ErrorState message={shops.error.message} onRetry={() => shops.refetch()} />
      ) : demand.length === 0 ? (
        <EmptyBlock icon={<ShoppingBag className="size-8" aria-hidden="true" />} title="No shops near you yet"
          body={`We are adding partners in ${CITY_NAMES[area.city]}. Try another area, or check back soon.`} />
      ) : <div className="grid grid-cols-1 gap-3 md:grid-cols-2">{demand.map((r) => <DemandRow key={r.id} card={r} />)}</div>}
    </>
  );
}

/** What a search finds in every service, near the chosen address. */
function Found({ words }: { words: string }) {
  const { area, near } = useLocation();
  const results = useQuery({
    queryKey: ["search", "all", words, area.name, near], queryFn: () => publicApi.catalog.search(words, near, undefined, area.city),
  });
  if (results.isPending) return <Skeleton className="mt-6 h-40" />;
  if (!results.data) return <div className="mt-6"><ErrorState message={results.error.message} onRetry={() => results.refetch()} /></div>;
  const shops = results.data.restaurants.slice(0, 6);
  const items = results.data.items.slice(0, 10);
  if (shops.length + items.length === 0) {
    return (
      <div className="mt-6">
        <EmptyBlock icon={<Search className="size-8" aria-hidden="true" />} title={`Nothing found for “${words}”`} body="Try a dish, a product or the name of a shop." />
      </div>
    );
  }
  return (
    <>
      {shops.length > 0 && (
        <>
          <SectionTitle>Shops</SectionTitle>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">{shops.map((r) => <DemandRow key={r.id} card={r} />)}</div>
        </>
      )}
      {items.length > 0 && (
        <>
          <SectionTitle>Dishes and products</SectionTitle>
          <ul className="divide-y divide-border rounded-2xl border border-border">
            {items.map((h) => <SearchHit key={`${h.restaurant_id}/${h.item.id}`} hit={h} vertical={h.vertical} />)}
          </ul>
        </>
      )}
    </>
  );
}

/** The search box over the dishes and shops. What is typed stands in the address: it is still there after a look at a shop. */
function Discover() {
  const search = useSearchBox();
  return (
    <>
      <label className="-mt-2 flex items-center gap-2 rounded-full bg-surface-muted px-4 py-3 focus-within:ring-2 focus-within:ring-primary">
        <Search className="size-5 text-muted" aria-hidden="true" />
        <span className="sr-only">Search Yummy Chops</span>
        <input type="search" value={search.text} onChange={(e) => search.type(e.target.value)} maxLength={60} placeholder="Search Yummy Chops"
          className="w-full bg-transparent outline-none placeholder:text-muted" />
      </label>
      {search.words ? <Found words={search.words} /> : <><DishFeed /><MostInDemand /></>}
    </>
  );
}

export default function DiscoverPage() {
  return (
    <div className="pb-28 md:pb-12">
      <div className="gm-hero">
        <div className="container-page flex items-center justify-between pb-14 pt-8">
          <h1 className="text-4xl font-black text-white">Discover</h1>
          <Search className="size-16 text-white/70" aria-hidden="true" />
        </div>
      </div>
      <div className="container-page"><Suspense><Discover /></Suspense></div>
    </div>
  );
}
