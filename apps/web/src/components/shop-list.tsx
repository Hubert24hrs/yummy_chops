"use client";

import type { MerchantVertical, RestaurantCard } from "@gudmeal/api-client";
import { ErrorState, MapView, Skeleton, cn, type MapPin } from "@gudmeal/ui";
import { List, Map as MapIcon, Search } from "lucide-react";
import { useState, type ReactNode } from "react";
import { CITY_NAMES, useLocation } from "@/lib/location";
import { GOOGLE_MAPS_BROWSER_KEY } from "@/lib/maps";
import { serviceCopy } from "@/lib/services";
import { CHIPS, PRICES, SORTS, useShopFilters, useShops } from "@/lib/shop-filters";
import { EmptyBlock, FilterPill, MerchantCard, SectionTitle, SelectPill } from "./storefront";

/** The order of a list of shops and what narrows it down, in one row (on a phone it scrolls). `children`: what only this page has. */
export function ShopChips({ children }: { children?: ReactNode }) {
  const { sort, has, set, toggle } = useShopFilters();
  return (
    <div role="group" aria-label="Filters" className="-mx-4 flex gap-2 overflow-x-auto px-4 py-1 [scrollbar-width:none] md:mx-0 md:flex-wrap md:overflow-visible md:px-0">
      <SelectPill label="Sort by" value={sort} options={Object.entries(SORTS)} onChange={(v) => set("sort", v === "recommended" ? null : v)} />
      {children}
      {CHIPS.map((c) => <FilterPill key={c.name} selected={has(c.name, c.value)} onClick={() => toggle(c.name, c.value)}>{c.label}</FilterPill>)}
      {PRICES.map((p) => (
        <FilterPill key={p.value} selected={has("price", p.value)} onClick={() => toggle("price", p.value)}>
          {p.label}<span className="sr-only"> {p.words}</span>
        </FilterPill>
      ))}
    </div>
  );
}

function ViewSwitch() {
  const { onMap, set } = useShopFilters();
  const view = (map: boolean, label: string, Icon: typeof List) => (
    <button type="button" aria-pressed={onMap === map} onClick={() => set("view", map ? "map" : null)}
      className={cn("inline-flex min-h-11 items-center gap-1.5 rounded-full px-4 text-sm font-semibold", onMap === map ? "bg-surface text-text shadow-sm" : "text-muted")}>
      <Icon className="size-4" aria-hidden="true" /> {label}
    </button>
  );
  return <div role="group" aria-label="Show the shops as" className="flex rounded-full bg-surface-muted p-0.5">{view(false, "List", List)}{view(true, "Map", MapIcon)}</div>;
}

/**
 * The shops of a service near the chosen address, as a list or on a map, with what was chosen in `ShopChips`. The map only
 * comes on top of the same list: a tap on a pin brings that shop to its top, and nobody needs the map to get to a shop.
 */
export function ShopList({ vertical, title, words, onClearWords, card: Card = MerchantCard }: {
  vertical: MerchantVertical; title: ReactNode;
  /** What is typed into the page's search box, or nothing. */
  words: string; onClearWords: () => void;
  card?: (props: { card: RestaurantCard }) => ReactNode;
}) {
  const { area } = useLocation();
  const { ask, filtered, clear, onMap } = useShopFilters();
  const service = serviceCopy(vertical);
  const [tapped, setTapped] = useState<string | null>(null);
  const everything = useShops(vertical);
  const list = useShops(vertical, words ? { ...ask, q: words } : ask);
  const shops = list.data ?? [];
  const first = onMap ? shops.find((s) => s.id === tapped) : undefined;
  const link = "min-h-11 px-3 font-semibold text-primary";

  return (
    <>
      <SectionTitle action={<ViewSwitch />}>{title}</SectionTitle>
      {/* Always there, so that a screen reader says the number again after a filter was changed. */}
      <p role="status" className="-mt-2 mb-3 min-h-5 text-sm text-muted">
        {list.data && (shops.length > 0 ? `${shops.length} found near ${area.name}` : <span className="sr-only">Nothing found</span>)}
      </p>
      {list.isPending ? (
        <div className="grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3">{[0, 1, 2].map((i) => <Skeleton key={i} className="aspect-[16/10] rounded-3xl" />)}</div>
      ) : !list.data ? (
        <ErrorState message={list.error.message} onRetry={() => list.refetch()} />
      ) : shops.length > 0 ? (
        <>
          {onMap && <ShopMap shops={shops} tapped={first} onTap={setTapped} />}
          <ul className="grid grid-cols-1 gap-7 md:grid-cols-2 lg:grid-cols-3">
            {(first ? [first, ...shops.filter((s) => s !== first)] : shops).map((s) => (
              <li key={s.id} className={cn(s === first && "rounded-3xl ring-2 ring-primary ring-offset-4 ring-offset-background")}><Card card={s} /></li>
            ))}
          </ul>
        </>
      ) : everything.data?.length === 0 ? (
        <EmptyBlock icon={<service.icon className="size-8" aria-hidden="true" />} title={`No ${service.shops} near you yet`}
          body={`We are adding partners in ${CITY_NAMES[area.city]}. Try another area, or check back soon.`} />
      ) : filtered ? (
        <EmptyBlock icon={<Search className="size-8" aria-hidden="true" />} title="No shop fits these filters" body="Try fewer of them, or another area."
          action={<button type="button" className={link} onClick={clear}>Clear filters</button>} />
      ) : (
        <EmptyBlock icon={<Search className="size-8" aria-hidden="true" />} title={`None of the ${service.shops} here matches “${words}”`}
          body="Check the spelling, or try another word."
          action={<button type="button" className={link} onClick={onClearWords}>Clear search</button>} />
      )}
    </>
  );
}

function ShopMap({ shops, tapped, onTap }: { shops: RestaurantCard[]; tapped?: RestaurantCard; onTap: (id: string) => void }) {
  const { area, near } = useLocation();
  const pins: MapPin[] = [
    { point: near, kind: "you", label: area.name },
    ...shops.flatMap(({ id, name, location }) => (location ? [{ point: location, kind: "place" as const, id, label: name }] : [])),
  ];
  return (
    <div className="mb-6 space-y-1 text-sm">
      <MapView height={320} pins={pins} connect={false} selectedId={tapped?.id} onPinClick={onTap} googleKey={GOOGLE_MAPS_BROWSER_KEY} />
      <p role="status" className="font-semibold">{tapped ? `${tapped.name} is the first one below.` : "Tap a shop on the map to see it first in the list."}</p>
      <p className="text-muted">Distances and times are estimates. Checkout shows the exact delivery fee and arrival time.</p>
    </div>
  );
}
