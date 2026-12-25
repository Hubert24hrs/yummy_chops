"use client";

import { Button } from "@gudmeal/ui";
import { RotateCcw } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useApi } from "@/lib/api";
import { cartKey, useCart } from "@/lib/cart";
import { useAction } from "@/lib/order-actions";

/**
 * "Order again": what the shop still sells goes into the cart, at today's prices, and the cart opens. When it no longer
 * sells everything, the customer reads what is left out first.
 */
export function OrderAgainButton({ orderId }: { orderId: string }) {
  const api = useApi();
  const router = useRouter();
  const { add } = useCart();
  const again = useAction({
    mutationFn: () => api.orders.reorder(orderId),
    onSuccess: (quote) => {
      for (const ln of quote.lines) {
        const notes = ln.notes ?? undefined;
        add(quote.restaurant_id, quote.restaurant_name, {
          key: cartKey(quote.restaurant_id, ln.item_id, ln.selections, notes), item_id: ln.item_id, name: ln.name,
          unit_price_kobo: ln.unit_price_kobo + ln.options_unit_price_kobo, quantity: ln.quantity, selections: ln.selections,
          selection_labels: ln.selection_labels, notes,
        });
      }
      if (!quote.missing?.length) router.push("/cart");
    },
  });
  const missing = [...new Set(again.data?.missing)];
  if (missing.length > 0) {
    return (
      <div role="status" className="text-sm">
        <p><strong>Not sold any more: {missing.join(", ")}.</strong> Everything else is in your cart.</p>
        <Link href="/cart" className="inline-flex min-h-11 items-center font-bold text-primary underline">Open your cart</Link>
      </div>
    );
  }
  return (
    <div className="space-y-2">
      {/* Busy until the cart is open: once more would put everything into it twice. */}
      <Button variant="outline" block className="min-h-11" loading={again.isPending || again.isSuccess} onClick={() => again.mutate()}>
        <RotateCcw className="size-4" aria-hidden="true" /> Order again
      </Button>
      {again.error && <p role="alert" className="text-sm text-danger">{again.error.message}</p>}
    </div>
  );
}
