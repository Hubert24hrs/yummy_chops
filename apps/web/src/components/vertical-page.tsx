"use client";

import type { MerchantVertical } from "@gudmeal/api-client";
import { ErrorState, Skeleton } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, Search } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo } from "react";
import { publicApi } from "@/lib/api";
import { useServiceClosed } from "@/lib/closed-services";
import { useLocation } from "@/lib/location";
import { serviceCopy } from "@/lib/services";
import { useSearchBox, useShopFilters, useShops } from "@/lib/shop-filters";
import { SearchHit } from "./search-hit";
import { ShopChips, ShopList } from "./shop-list";
import { AddressPill, BrandTile, CategoryBubble, EmptyBlock, SectionTitle, SelectPill, ServiceNote } from "./storefront";

/** A service page: Order Food, Pharmacy, Beauty & Skin Care, Shop & Groceries or Buy Foodstuff. */
export function VerticalPage({ vertical }: { vertical: MerchantVertical }) {
  const router = useRouter();
  const { area, near } = useLocation();
  const { ask, category, cuisine, filtered, onMap, set } = useShopFilters();
  const search = useSearchBox();
  const service = serviceCopy(vertical);
  const closed = useServiceClosed(vertical);
  const title = service.title;
  const ItemIcon = service.icon;

  const cats = useQuery({ queryKey: ["categories", vertical, area.city], queryFn: () => publicApi.catalog.categories(vertical, area.city) });
  const all = useShops(vertical);
  const hits = useQuery({
    queryKey: ["search", vertical, search.words, area.name, near],
    queryFn: () => publicApi.catalog.search(search.words, near, vertical, area.city),
    enabled: Boolean(search.words),
  });
  // The search itself knows no filters: only what is sold by a shop that fits them is shown.
  const fitting = useShops(vertical, ask);
  const found = (hits.data?.items ?? []).filter((h) => !filtered || fitting.data?.some((s) => s.id === h.restaurant_id)).slice(0, 6);
  const cuisines = useMemo(() => [...new Set([...(all.data ?? []).flatMap((m) => m.cuisines), ...(cuisine ? [cuisine] : [])])].sort(), [all.data, cuisine]);
  const popular = useMemo(() => [...(all.data ?? [])].sort((a, b) => b.rating - a.rating).slice(0, 10), [all.data]);

  return (
    <div className="container-page pb-28 pt-4 md:pb-12">
      <div className="flex items-center gap-2">
        <button type="button" onClick={() => router.back()} aria-label="Back" className="grid size-11 place-items-center rounded-full hover:bg-surface-muted">
          <ArrowLeft className="size-5" aria-hidden="true" />
        </button>
        <div className="flex flex-1 justify-center"><AddressPill /></div>
        <span className="size-11" aria-hidden="true" />
      </div>
      <h1 className="mt-4 text-4xl font-black tracking-tight">{title}</h1>
      {closed ? (
        <div className="mt-6">
          <EmptyBlock
            icon={<ItemIcon className="size-8" aria-hidden="true" />}
            title={`${service.shops.charAt(0).toUpperCase()}${service.shops.slice(1)} are coming soon`}
            body="You can't order here yet. We'll open this section as soon as we may."
            action={<Link href="/" className="inline-flex min-h-11 items-center font-semibold text-primary">See what else you can order</Link>}
          />
        </div>
      ) : (
        <>
          {service.note && <ServiceNote className="mt-3">{service.note}</ServiceNote>}

          <label className="mt-4 flex items-center gap-2 rounded-full bg-surface-muted px-4 py-3 focus-within:ring-2 focus-within:ring-primary">
            <Search className="size-5 text-muted" aria-hidden="true" />
            <span className="sr-only">Search in {title}</span>
            <input type="search" value={search.text} onChange={(e) => search.type(e.target.value)} maxLength={60} placeholder={`Search in ${service.searchIn}`}
              className="w-full bg-transparent outline-none placeholder:text-muted" />
          </label>

          <div className="-mx-4 mt-4 flex gap-1 overflow-x-auto px-2 pb-1 [scrollbar-width:none]">
            {cats.isLoading && <Skeleton className="h-24 w-full" />}
            {(cats.data ?? []).map((c) => (
              <CategoryBubble key={c.id} label={c.name} emoji={c.emoji} selected={category === c.id}
                onClick={() => set("category", category === c.id ? null : c.id)} />
            ))}
          </div>

          <div className="mt-3">
            <ShopChips>
              <SelectPill label={service.typeFilter} value={cuisine ?? ""} options={[["", "Any"], ...cuisines.map((c): [string, string] => [c, c])]}
                onChange={(c) => set("cuisine", c || null)} />
            </ShopChips>
          </div>

          {!search.words && !filtered && !onMap && popular.length > 0 && (
            <>
              <SectionTitle info="Highest-rated near you">{service.popular}</SectionTitle>
              <div className="-mx-4 flex gap-3 overflow-x-auto px-4 pb-1 [scrollbar-width:none]">
                {popular.map((r) => <BrandTile key={r.id} card={r} />)}
              </div>
            </>
          )}

          {search.words && (!hits.data || found.length > 0) && (
            <>
              <SectionTitle>{service.items}</SectionTitle>
              {hits.data ? (
                <ul className="divide-y divide-border rounded-2xl border border-border">
                  {found.map((h) => <SearchHit key={`${h.restaurant_id}/${h.item.id}`} hit={h} vertical={vertical} />)}
                </ul>
              ) : hits.error ? <ErrorState message={hits.error.message} onRetry={() => hits.refetch()} /> : <Skeleton className="h-24" />}
            </>
          )}

          <ShopList vertical={vertical} words={search.words} onClearWords={() => search.type("")}
            title={category ? (cats.data?.find((c) => c.id === category)?.name ?? "Results") : service.allShops} />
        </>
      )}
    </div>
  );
}
