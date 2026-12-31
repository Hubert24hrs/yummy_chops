"use client";

import { ErrorState, Skeleton } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useEffect, useRef } from "react";
import { useApi } from "@/lib/api";
import { branchLine } from "@/lib/branch";
import { useMyShops } from "@/lib/shops";
import { OrderCard } from "./order-card";

/** An order that is not on the board, mostly because it is over: how it ended. A notice, a complaint or the list of finished
 * orders leads to it. `from`: the page to go back to. */
export function OtherOrder({ id, rid, from }: { id: string; rid: string; from: string }) {
  const api = useApi();
  const order = useQuery({ queryKey: ["order", id], queryFn: () => api.orders.get(id) });
  // A request to our team can be about any shop of this person. Only the order's own board keeps up with it, and can change it.
  const at = order.data?.restaurant_id;
  const other = useMyShops().data?.find((m) => m.restaurant.id === at && at !== rid)?.restaurant;
  const box = useRef<HTMLElement>(null);
  useEffect(() => box.current?.focus(), []); // it scrolls there too, from far down in a long list
  return (
    <section ref={box} tabIndex={-1} aria-label="The order you opened" className="max-w-md space-y-2">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-sm font-semibold">The order you opened</h2>
        <Link href={from} className="flex min-h-11 items-center px-2 text-sm font-semibold text-primary-strong underline">Close</Link>
      </div>
      {order.isLoading ? <Skeleton className="h-48" />
        : !order.data ? <ErrorState message={order.error?.message ?? "Unavailable"} onRetry={() => order.refetch()} />
        : other ? (
          <p className="break-words text-sm">
            Order #{order.data.short_code} is at {other.name}, {branchLine(other)}.{" "}
            <Link href={`/r/${other.id}/orders?order=${id}`} className="inline-flex min-h-11 items-center font-semibold text-primary-strong underline">See it there</Link>
          </p>
        ) : <OrderCard order={order.data} rid={rid} asOf={order.dataUpdatedAt} ticked={[]} onTick={() => undefined} />}
    </section>
  );
}
