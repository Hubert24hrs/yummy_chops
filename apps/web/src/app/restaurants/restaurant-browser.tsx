"use client";

import { Input } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { RestaurantCard } from "@/components/restaurant-card";
import { ShopChips, ShopList } from "@/components/shop-list";
import { FilterPill } from "@/components/storefront";
import { publicApi } from "@/lib/api";
import { serviceCopy } from "@/lib/services";
import { useSearchBox, useShopFilters } from "@/lib/shop-filters";

export function RestaurantBrowser() {
  const { cuisine = "", set } = useShopFilters();
  const search = useSearchBox();
  const cuisines = useQuery({ queryKey: ["cuisines"], queryFn: () => publicApi.catalog.cuisines() });

  return (
    <div className="mt-6 space-y-4">
      <label className="relative block">
        <span className="sr-only">Search restaurants</span>
        <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted" aria-hidden="true" />
        <Input type="search" value={search.text} onChange={(e) => search.type(e.target.value)} maxLength={60} placeholder="Search jollof, suya, shawarma…" className="pl-9" />
      </label>
      <div className="-mx-4 flex gap-2 overflow-x-auto px-4 py-1 [scrollbar-width:none] md:mx-0 md:flex-wrap md:overflow-visible md:px-0" role="group" aria-label="Cuisines">
        {["", ...(cuisines.data ?? []).map((c) => c.name)].map((name) => (
          <FilterPill key={name || "all"} selected={cuisine === name} onClick={() => set("cuisine", name || null)}>{name || "All"}</FilterPill>
        ))}
      </div>
      <ShopChips />
      <ShopList vertical="food" title={serviceCopy("food").allShops} words={search.words} onClearWords={() => search.type("")} card={RestaurantCard} />
    </div>
  );
}
