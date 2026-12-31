"use client";

import type { Order } from "@gudmeal/api-client";
import { Button, cn } from "@gudmeal/ui";
import { useQueryClient } from "@tanstack/react-query";
import { RotateCcw } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { LONG_LABEL, Problem } from "@/components/order-parts";
import { publicApi, useApi } from "@/lib/api";
import { cartItemFrom, useCart, type NewCartItem } from "@/lib/cart";
import { useAction } from "@/lib/order-actions";

/**
 * "Order again": what the shop still sells goes into the cart, at today's prices, and the cart opens; it says what is left
 * out. What is in the cart already counts, so that pressing it once more later does not order everything twice. When
 * nothing of it is sold any more, the cart stays as it was.
 */
export function OrderAgainButton({ order }: { order: Pick<Order, "id" | "lines"> }) {
  const api = useApi();
  const qc = useQueryClient();
  const router = useRouter();
  const { cart, add, tell } = useCart();
  const again = useAction({
    mutationFn: async () => {
      const found = await api.orders.reorderLines(order.id);
      const items: NewCartItem[] = [];
      const missing = [...found.missing];
      if (found.lines.length > 0) {
        // The answer says which things and how many. Their names and prices are on the menu, which the cart shows them with.
        const menu = await qc.fetchQuery({
          queryKey: ["restaurant", found.restaurant_id], queryFn: () => publicApi.catalog.restaurant(found.restaurant_id), staleTime: 0, networkMode: "always",
        });
        for (const line of found.lines) {
          const item = cartItemFrom(line, menu);
          if (item) items.push(item);
          else missing.push(order.lines.find((old) => old.item_id === line.item_id)?.name ?? "Something else");
        }
      }
      return { shop: { id: found.restaurant_id, name: found.restaurant_name }, items, missing: [...new Set(missing)].join(", ") };
    },
    onSuccess: ({ shop, items, missing }) => {
      if (items.length === 0) return;
      const there = new Map(cart.items.map((i) => [i.key, i.quantity]));
      for (const item of items) {
        const has = Math.min(item.quantity, there.get(item.key) ?? 0);
        there.set(item.key, (there.get(item.key) ?? 0) - has);
        if (item.quantity > has) add(shop.id, shop.name, { ...item, quantity: item.quantity - has });
      }
      tell(missing ? { text: `Not sold any more: ${missing}`, keys: [] } : null);
      router.push("/cart");
    },
  });
  if (again.data?.items.length === 0) {
    const { shop, missing } = again.data;
    return (
      <div role="status" className="text-sm">
        <p><strong>Nothing of this order is sold any more{missing && `: ${missing}`}.</strong> Your cart is as it was.</p>
        <Link href={`/restaurants/${shop.id}`} className="inline-flex min-h-11 items-center font-bold text-primary underline">See what {shop.name} has</Link>
      </div>
    );
  }
  return (
    <div className="space-y-2">
      {/* Busy until the cart is open: once more would put everything into it twice. */}
      <Button variant="outline" block className={cn("min-h-11", LONG_LABEL)} loading={again.isPending || again.isSuccess} onClick={() => again.mutate()}>
        <RotateCcw className="size-4 shrink-0" aria-hidden="true" /> Order again
      </Button>
      <Problem error={again.error} />
    </div>
  );
}
