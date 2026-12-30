"use client";

import type { RestaurantCard } from "@gudmeal/api-client";
import { formatNaira } from "@gudmeal/api-client";
import { cn } from "@gudmeal/ui";
import { ChevronDown, Info, MapPin, ThumbsUp, Bike } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { CITY_NAMES, useLocation } from "@/lib/location";
import { ratingPercent } from "@/lib/ratings";
import { whyNoOrders } from "@/lib/shop-state";
import { AreaOptions } from "./area-options";
import { FavouriteHeart } from "./favourite-heart";
import { BeautyArt, FoodArt, GroceryArt, MarketArt, PharmacyArt } from "./illustrations";
import { OfferTag } from "./offer";

/** Delivery-area pill (Home and the service pages). A native select grouped by city keeps it accessible everywhere. */
export function AddressPill({ onDark = false }: { onDark?: boolean }) {
  const { area, setArea } = useLocation();
  return (
    <label
      className={cn(
        "relative inline-flex min-h-11 items-center gap-1.5 rounded-full py-2 pl-4 pr-9 text-[15px] font-bold shadow-sm has-[select:focus-visible]:ring-2 has-[select:focus-visible]:ring-primary",
        onDark ? "bg-white/90 text-[#3A1A0C]" : "bg-surface-muted text-text",
      )}
    >
      <MapPin className="size-4 text-primary" aria-hidden="true" />
      <span className="sr-only">Delivery area</span>
      <span aria-hidden="true">{area.name}, {CITY_NAMES[area.city]}</span>
      <ChevronDown className="pointer-events-none absolute right-3 size-4" aria-hidden="true" />
      <select
        value={area.name}
        onChange={(e) => setArea(e.target.value)}
        className="absolute inset-0 size-full cursor-pointer appearance-none opacity-0"
        aria-label={`Delivery area: ${area.name}, ${CITY_NAMES[area.city]}`}
      >
        <AreaOptions />
      </select>
    </label>
  );
}

export function SectionTitle({ children, info, action }: { children: ReactNode; info?: string; action?: ReactNode }) {
  return (
    <div className="mb-3 mt-7 flex flex-wrap items-center gap-2">
      <h2 className="text-xl font-extrabold tracking-tight sm:text-2xl">{children}</h2>
      {info && (
        <span title={info} className="text-muted">
          <Info className="size-4" aria-hidden="true" />
          <span className="sr-only">{info}</span>
        </span>
      )}
      {action && <div className="ml-auto">{action}</div>}
    </div>
  );
}

const FOOD = [["#E0040B", "#F5A21A"], ["#B4442A", "#F28C5B"], ["#7A2E12", "#E2762E"], ["#6B2410", "#E8C468"]];
const BEAUTY = [["#C2557A", "#F6B9C6"], ["#6E4AA8", "#E2C7F4"], ["#2E8B1E", "#BFE5B0"]];
const GROCERY = [["#1F7A4D", "#BFE8CF"], ["#2B6CB0", "#CFE3F7"], ["#8A6A1F", "#F3E2A9"]];
const PHARMACY = [["#12746B", "#BDEBE4"], ["#2B5FA8", "#CADDF6"]];
const MARKET = [["#9A4A1B", "#F4CF9C"], ["#3F7A2E", "#D6ECB8"]];
/** Colours and artwork per kind of shop, the same as the mobile app's. */
const ART: Record<string, { palette: string[][]; Art: typeof FoodArt }> = {
  food: { palette: FOOD, Art: FoodArt },
  beauty: { palette: BEAUTY, Art: BeautyArt },
  grocery: { palette: GROCERY, Art: GroceryArt },
  pharmacy: { palette: PHARMACY, Art: PharmacyArt },
  market: { palette: MARKET, Art: MarketArt },
};

/** Store artwork until partners upload photos: warm gradient, initials (unless the name is right there) and an
 * original illustration. */
export function MerchantArt({ card, className, compact = false, initials: withInitials = true }: { card: Pick<RestaurantCard, "id" | "name" | "vertical" | "cover_url">; className?: string; compact?: boolean; initials?: boolean }) {
  if (card.cover_url) {
    // eslint-disable-next-line @next/next/no-img-element
    return <img src={card.cover_url} alt="" className={cn("object-cover", className)} />;
  }
  const { palette, Art } = ART[card.vertical] ?? ART.food!;
  const [a, b] = palette[[...card.id].reduce((n, c) => n + c.charCodeAt(0), 0) % palette.length]!;
  const initials = card.name.split(/\s+/).filter((w) => w && w !== "&").slice(0, 2).map((w) => w[0]).join("");
  return (
    <div className={cn("relative overflow-hidden", className)} style={{ background: `linear-gradient(135deg, ${b}, ${a})` }} aria-hidden="true">
      <Art className={cn("absolute", compact ? "-bottom-2 -right-2 w-[90%]" : "-bottom-3 -right-3 w-[48%] max-w-[220px]")} />
      {withInitials && <span className={cn("absolute bottom-2 left-3 font-extrabold text-white drop-shadow", compact ? "text-2xl" : "text-4xl")}>{initials}</span>}
    </div>
  );
}


/** The kind of shop, when it is worth saying: "Shopper" on a market where someone buys for you. */
export function ShopBadge({ children }: { children: ReactNode }) {
  return <span className="shrink-0 rounded-full bg-secondary-soft px-2 py-0.5 text-xs font-bold text-secondary">{children}</span>;
}

/** Something customers should know before they shop (over-the-counter only, market measures). */
export function ServiceNote({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <p role="note" className={cn("flex items-start gap-2 rounded-xl bg-secondary-soft p-3 text-sm text-secondary", className)}>
      <Info className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
      <span>{children}</span>
    </p>
  );
}

/** "₦1,700 delivery": next to a shop, a price alone could be the price of anything. Nothing while it is not known. */
export function deliveryLabel(card: RestaurantCard): string {
  if (card.delivers_to_location === false) return "Pickup only";
  if (card.delivery_fee_kobo === null) return "";
  return card.delivery_fee_kobo === 0 ? "Free delivery" : `${formatNaira(card.delivery_fee_kobo)} delivery`;
}

/** Square logo tile ("Popular brands", "These are for you"). */
export function BrandTile({ card }: { card: RestaurantCard }) {
  const closed = whyNoOrders(card);
  const promo = card.promotions?.[0];
  const fee = deliveryLabel(card);
  const tag = "mt-1 inline-block max-w-full break-words rounded-md px-1.5 py-0.5 text-[11px] font-bold";
  return (
    <Link href={`/restaurants/${card.id}`} className="block w-[104px] shrink-0 text-center focus-visible:outline-none">
      <MerchantArt card={card} compact className={cn("size-[104px] rounded-2xl transition-transform hover:-translate-y-0.5", closed && "opacity-60")} />
      <p className="mt-1.5 line-clamp-2 break-words text-sm font-semibold leading-snug">{card.name}</p>
      {closed ? <p className="mt-1 break-words text-xs text-muted">{closed}</p>
        : promo ? <span className={cn(tag, "bg-primary text-on-primary")}><span className="block">Promo</span>Code: {promo.code}</span>
          : fee && <span className={cn(tag, "bg-secondary-soft text-secondary")}>{fee}</span>}
    </Link>
  );
}

/** Large store card: art, promo tag, favourite heart, rating, ETA and delivery fee, and why when it takes no orders. */
export function MerchantCard({ card }: { card: RestaurantCard }) {
  const closed = whyNoOrders(card);
  const promo = card.promotions?.[0];
  const fee = deliveryLabel(card);
  return (
    <article className="relative">
      <Link href={`/restaurants/${card.id}`} className="group block rounded-3xl focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary">
        <div className="relative overflow-hidden rounded-3xl">
          <MerchantArt card={card} className={cn("aspect-[16/8] w-full transition-transform group-hover:scale-[1.01]", closed && "opacity-60")} />
          {promo && <span className="absolute left-3 right-16 top-3"><OfferTag offer={promo} /></span>}
          {closed && (
            <span className={cn("absolute inset-0 grid justify-items-center p-3", promo ? "items-end" : "items-center")}>
              <span className="rounded-2xl bg-black/70 px-4 py-1.5 text-center text-sm font-bold text-white">{closed}</span>
            </span>
          )}
        </div>
        <h3 className="mt-2.5 flex items-center gap-2 text-lg font-extrabold">
          {card.name}
          {card.badge && <ShopBadge>{card.badge}</ShopBadge>}
        </h3>
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-muted">
          {card.rating > 0 && <ThumbsUp className="size-4 text-secondary" aria-hidden="true" />} {ratingPercent(card.rating)}
          {card.eta_minutes !== null && <span>· {card.eta_minutes} min</span>}
          {fee && <span className="flex items-center gap-1">· <Bike className="size-4" aria-hidden="true" /> {fee}</span>}
          {card.cuisines.length > 0 && <span>· {card.cuisines.slice(0, 2).join(", ")}</span>}
        </p>
      </Link>
      <FavouriteHeart shop={card} className="absolute right-3 top-3" />
    </article>
  );
}

export function CategoryBubble({ label, emoji, selected, onClick }: { label: string; emoji: string; selected: boolean; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} aria-pressed={selected} className="flex w-[84px] shrink-0 flex-col items-center gap-1.5 focus-visible:outline-none">
      <span className={cn("grid size-[68px] place-items-center rounded-full border-2 text-3xl transition-colors", selected ? "border-primary bg-primary-soft" : "border-transparent bg-surface-muted")} aria-hidden="true">
        {emoji}
      </span>
      <span className={cn("max-w-full truncate text-[13px]", selected ? "font-extrabold" : "font-medium")}>{label}</span>
    </button>
  );
}

/** `relative`: words for screen readers in a pill stay with it. Without that they stand beside the row that slides, and the
 * whole page becomes wider than the phone. */
const PILL = "relative inline-flex min-h-11 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border px-4 py-2 text-sm font-semibold";
const PILL_ON = "border-primary bg-primary-soft", PILL_OFF = "border-transparent bg-surface-muted";

export function FilterPill({ children, selected = false, onClick }: { children: ReactNode; selected?: boolean; onClick: () => void }) {
  return <button type="button" onClick={onClick} aria-pressed={selected} className={cn(PILL, selected ? PILL_ON : PILL_OFF)}>{children}</button>;
}

/** A pill that opens the device's own list. `options`: what can be chosen, by value; the first one is "nothing chosen". */
export function SelectPill({ label, value, options, onChange }: {
  label: string; value: string; options: [value: string, words: string][]; onChange: (value: string) => void;
}) {
  const chosen = value !== options[0]?.[0];
  return (
    <label className={cn(PILL, chosen ? PILL_ON : PILL_OFF, "has-[select:focus-visible]:ring-2 has-[select:focus-visible]:ring-primary")}>
      <span aria-hidden="true">{(chosen && options.find(([v]) => v === value)?.[1]) || label}</span>
      <ChevronDown className="size-4" aria-hidden="true" />
      <select aria-label={label} value={value} onChange={(e) => onChange(e.target.value)} className="absolute inset-0 size-full cursor-pointer appearance-none opacity-0">
        {options.map(([v, words]) => <option key={v} value={v}>{words}</option>)}
      </select>
    </label>
  );
}

export function EmptyBlock({ icon, title, body, action }: { icon: ReactNode; title: string; body: string; action?: ReactNode }) {
  return (
    <div className="rounded-2xl border border-border px-5 py-8 text-center">
      <div className="mx-auto grid size-[76px] place-items-center rounded-full bg-surface-muted text-muted">{icon}</div>
      <p className="mt-3 text-lg font-extrabold">{title}</p>
      <p className="mt-1 text-muted">{body}</p>
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}
