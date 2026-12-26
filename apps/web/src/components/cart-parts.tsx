"use client";

import type { MenuItem, OptionGroup, RestaurantDetail } from "@gudmeal/api-client";
import { Price, cn } from "@gudmeal/ui";
import { TriangleAlert, UtensilsCrossed } from "lucide-react";
import type { CartItem, CartShop } from "@/lib/cart";
import { takesOrders } from "@/lib/shop-state";
import { Stepper } from "./stepper";

/** How many suggestions "You might also like" shows. */
const SUGGESTIONS = 10;

/** "1 product from Shop", "3 products from Shop", "5 products from 3 shops". */
export function cartSummary(shops: CartShop[]): { products: string; from: string } {
  const n = shops.reduce((sum, s) => sum + s.count, 0);
  return {
    products: `${n} ${n === 1 ? "product" : "products"} from`,
    from: shops.length === 1 ? shops[0]!.restaurant_name : `${shops.length} shops`,
  };
}

/** A menu item's photo, or a soft placeholder with its emoji (or a plate) until the shop uploads one. */
export function Thumb({ item, className }: { item?: Pick<MenuItem, "image_url" | "emoji"> | null; className?: string }) {
  return (
    <span className={cn("grid shrink-0 place-items-center overflow-hidden rounded-2xl bg-primary-soft text-primary", className)}>
      {item?.image_url ? (
        // eslint-disable-next-line @next/next/no-img-element -- shop photos come from many hosts
        <img src={item.image_url} alt="" className="size-full object-cover" />
      ) : item?.emoji ? (
        <span className="text-3xl" aria-hidden="true">{item.emoji}</span>
      ) : (
        <UtensilsCrossed className="size-6" aria-hidden="true" />
      )}
    </span>
  );
}

/** One line of the cart. `problem`: why it can't be ordered as it is. `max`: what there is of it. */
export function CartRow({ item, product, problem, max, onQuantity, onRemove }: {
  item: CartItem; product?: MenuItem; problem: string | null; max?: number;
  onQuantity: (key: string, quantity: number) => void; onRemove: (key: string) => void;
}) {
  return (
    <li className="flex items-center gap-4">
      <Thumb item={product} className="size-16 sm:size-20" />
      <div className="min-w-0 flex-1">
        <p className="break-words font-semibold leading-snug">{item.name}</p>
        {problem && (
          <p className="flex items-start gap-1 text-sm font-semibold text-danger">
            <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" /> {problem}
          </p>
        )}
        {item.selection_labels.length > 0 && <p className="text-xs text-muted">{item.selection_labels.join(" · ")}</p>}
        {item.notes && <p className="text-xs italic text-muted">“{item.notes}”</p>}
        <Price kobo={item.unit_price_kobo * item.quantity} className="mt-1 block font-semibold" />
      </div>
      <Stepper name={item.name} value={item.quantity} max={max} onChange={(quantity) => onQuantity(item.key, quantity)} onRemove={() => onRemove(item.key)} />
    </li>
  );
}

export interface Suggestion { item: MenuItem; shop: RestaurantDetail }

/** Popular, available products of the shops in the cart that are not in it yet, most popular first. */
export function suggestions(details: RestaurantDetail[], inCart: Set<string>, limit = SUGGESTIONS): Suggestion[] {
  return details
    .filter((d) => takesOrders(d.restaurant))
    .flatMap((shop) => shop.sections.flatMap((s) => s.items).map((item) => ({ item, shop })))
    .filter(({ item, shop }) => item.is_available && item.is_active && !item.requires_prescription
      && !inCart.has(`${shop.restaurant.id}/${item.id}`))
    .sort((a, b) => b.item.popularity - a.item.popularity)
    .slice(0, limit);
}

export const needsChoice = (item: MenuItem, groups: Record<string, OptionGroup>) =>
  item.option_group_ids.some((id) => (groups[id]?.min_select ?? 1) > 0);
