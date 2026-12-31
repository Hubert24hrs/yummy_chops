"use client";

import { directionsUrl, formatNaira, type RestaurantDetail, type RewardVoucher } from "@gudmeal/api-client";
import { Button } from "@gudmeal/ui";
import { Navigation, Store, TicketPercent } from "lucide-react";
import { LONG_LABEL } from "@/components/order-parts";

/** Where they collect what they order from a shop, before they pay for it. */
export function CollectAt({ name, shop }: { name: string; shop: RestaurantDetail | undefined }) {
  const where = shop?.address || shop?.restaurant.area;
  return (
    <div className="flex items-start gap-4 py-4">
      <Store className="size-6 shrink-0" aria-hidden="true" />
      <div className="min-w-0 break-words">
        <p className="font-semibold">{name}</p>
        {where && <p className="text-sm text-muted">{where}</p>}
        {shop?.location && (
          <a href={directionsUrl(shop.location)} target="_blank" rel="noreferrer"
            className="inline-flex min-h-11 items-center gap-2 text-sm font-bold text-primary underline">
            <Navigation className="size-4 shrink-0" aria-hidden="true" /> Show it on the map<span className="sr-only">: {name}</span>
          </a>
        )}
      </div>
    </div>
  );
}

/**
 * Their own vouchers, which many would not look for behind "Got a promo code?". `goods`: what a voucher counts for, the things
 * of one shop; `shop`: its name, when there are several. `gift`: the voucher that they have just got for a friend's invitation.
 */
export function OwnVouchers({ vouchers, goods, shop, applied, gift, onUse, onTakeOff }: {
  vouchers: RewardVoucher[]; goods: number; shop: string | null; applied: string | null; gift?: string;
  onUse: (code: string) => void; onTakeOff: () => void;
}) {
  const words = (v: RewardVoucher) => {
    const off = `${formatNaira(v.value_kobo)} off`;
    const more = v.min_subtotal_kobo > goods ? `Add ${formatNaira(v.min_subtotal_kobo - goods)} more${shop ? ` from ${shop}` : ""}` : null;
    if (v.code === gift) return `${off} from your friend's invitation${more ? `. ${more} to use it.` : ""}`;
    if (v.code === applied) return `${off} this order${shop ? ` from ${shop}` : ""}`;
    if (more) return `${more} to use your ${off}.`;
    return `${off}${shop ? ` at ${shop}` : ""}${v.min_subtotal_kobo > 0 ? ` · orders from ${formatNaira(v.min_subtotal_kobo)}` : ""}`;
  };
  return (
    <ul aria-label="Your vouchers" className="divide-y divide-border border-t border-border">
      {vouchers.map((v) => (
        <li key={v.code} className="flex flex-wrap items-center gap-x-4 gap-y-2 py-3">
          <TicketPercent className="size-6 shrink-0 text-success" aria-hidden="true" />
          <p role={v.code === gift ? "status" : undefined} className="min-w-0 flex-1 basis-40 break-words text-sm font-semibold">{words(v)}</p>
          {v.code === applied ? (
            <Button variant="ghost" className={`min-h-11 ${LONG_LABEL}`} onClick={onTakeOff}>
              Take it off<span className="sr-only">: {formatNaira(v.value_kobo)} off</span>
            </Button>
          ) : v.min_subtotal_kobo <= goods && (
            <Button variant="outline" className={`min-h-11 ${LONG_LABEL}`} onClick={() => onUse(v.code)}>
              Use it<span className="sr-only">: {formatNaira(v.value_kobo)} off</span>
            </Button>
          )}
        </li>
      ))}
    </ul>
  );
}
