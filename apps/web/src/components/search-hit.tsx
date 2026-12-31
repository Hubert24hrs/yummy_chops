import { formatNaira, type MenuItem, type MerchantVertical } from "@gudmeal/api-client";
import { cn } from "@gudmeal/ui";
import Link from "next/link";
import { serviceCopy } from "@/lib/services";

/** One thing that a search found. A press opens it in the shop that was named with it (a branch may sell the menu of another one). */
export function SearchHit({ hit: { item, restaurant_id, restaurant_name }, vertical }: {
  hit: { item: MenuItem; restaurant_id: string; restaurant_name: string }; vertical?: MerchantVertical;
}) {
  const { icon: Icon } = serviceCopy(vertical);
  const there = item.is_available;
  return (
    <li>
      <Link href={`/restaurants/${restaurant_id}${there ? `?item=${encodeURIComponent(item.id)}` : ""}`} className="flex items-center gap-3 p-3 hover:bg-surface-muted">
        <span className="grid size-10 shrink-0 place-items-center rounded-full bg-primary-soft text-primary"><Icon className="size-5" aria-hidden="true" /></span>
        <span className="min-w-0 flex-1">
          <span className="block font-semibold">{item.name}{item.unit_label ? ` · ${item.unit_label}` : ""}</span>
          <span className="text-sm text-muted">{restaurant_name}</span>
        </span>
        <span className="text-right">
          <span className={cn("block font-bold", !there && "text-muted")}>{formatNaira(item.price_kobo)}</span>
          {!there && <span className="text-sm font-semibold">Sold out</span>}
        </span>
      </Link>
    </li>
  );
}
