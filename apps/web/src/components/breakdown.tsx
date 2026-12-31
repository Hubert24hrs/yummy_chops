import { formatNaira, type Quote } from "@gudmeal/api-client";
import { Price, cn } from "@gudmeal/ui";

/**
 * What makes up the price: products, delivery, every fee, VAT and a discount, each in a row of its own. `orders`: a price
 * that was asked for, or an order; of several shops it shows their sums. `smallUnder`: orders under this amount cost the
 * small order fee, where the page knows it.
 */
export function Breakdown({ orders, compact, smallUnder }: {
  orders: Pick<Quote, "fulfillment" | "breakdown">[]; compact?: boolean; smallUnder?: number;
}) {
  const sum = (pick: (breakdown: Quote["breakdown"]) => number | undefined) => orders.reduce((s, o) => s + (pick(o.breakdown) ?? 0), 0);
  const delivery = orders.some((o) => o.fulfillment === "delivery");
  const deliveryFee = sum((b) => b.delivery_fee_kobo);
  const freeWithPlus = delivery && deliveryFee === 0 && sum((b) => b.plus_savings_kobo) > 0;
  const small = sum((b) => b.small_order_fee_kobo);
  const discount = sum((b) => b.discount_kobo);
  const row = "flex items-center justify-between gap-3";
  return (
    <dl className={cn("space-y-2", compact ? "text-sm" : "space-y-3")}>
      <div className={row}><dt>Products</dt><dd><Price kobo={sum((b) => b.subtotal_kobo)} /></dd></div>
      {delivery && (
        <div className={row}>
          <dt>Delivery</dt>
          <dd>{freeWithPlus ? <span className="rounded-md bg-primary px-1.5 py-0.5 text-xs font-bold text-on-primary">FREE</span> : <Price kobo={deliveryFee} />}</dd>
        </div>
      )}
      <div className={row}><dt>Service fee</dt><dd><Price kobo={sum((b) => b.service_fee_kobo)} /></dd></div>
      {small > 0 && (
        <div className={row}>
          <dt>Small order fee{smallUnder ? ` (orders under ${formatNaira(smallUnder)})` : ""}</dt>
          <dd><Price kobo={small} /></dd>
        </div>
      )}
      <div className={row}><dt>VAT on fees</dt><dd><Price kobo={sum((b) => b.vat_kobo)} /></dd></div>
      {discount > 0 && <div className={cn(row, "text-success")}><dt>Discount</dt><dd>-<Price kobo={discount} /></dd></div>}
    </dl>
  );
}
