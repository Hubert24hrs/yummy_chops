"use client";

import { formatWhen } from "@gudmeal/api-client";
import { EmptyState, ErrorState, Price, Skeleton, StatusBadge } from "@gudmeal/ui";
import Link from "next/link";
import { use } from "react";
import { MOST_ORDERS, useFinishedOrders } from "@/lib/orders";
import { earningOf } from "../order-card";
import { OtherOrder } from "../other-order";

/** The orders that left the board: the customer has them, or they were called off. `?order=`: the one whose card is open. */
export default function FinishedOrders({ params, searchParams }: { params: Promise<{ rid: string }>; searchParams: Promise<{ order?: string | string[] }> }) {
  const { rid } = use(params);
  const [wanted] = [use(searchParams).order].flat();
  const here = `/r/${rid}/orders/finished`;
  const orders = useFinishedOrders(rid);
  return (
    <div className="space-y-4">
      {wanted && <OtherOrder key={wanted} id={wanted} rid={rid} from={here} />}
      {orders.isLoading ? <Skeleton className="h-64" />
        : !orders.data ? <ErrorState message={orders.error?.message ?? "Unavailable"} onRetry={() => orders.refetch()} />
        : orders.data.length === 0 ? <EmptyState title="No finished orders yet" body="An order comes here once the customer has it, or when it is called off." />
        : (
          <ul aria-label="Finished orders" className="divide-y divide-border rounded-lg border border-border bg-surface">
            {orders.data.map((order) => {
              const earning = earningOf(order);
              return (
                <li key={order.id}>
                  <Link href={`${here}?order=${order.id}`} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 px-4 py-3 hover:bg-surface-muted">
                    <span className="min-w-min flex-1">
                      <span className="block whitespace-nowrap font-display text-lg">#{order.short_code}</span>
                      <span className="block wrap-anywhere text-xs text-muted">{formatWhen(order.created_at)} · {order.customer_name ?? "Customer"}</span>
                    </span>
                    <span className="flex flex-col items-end gap-1 text-sm">
                      <StatusBadge status={order.status} />
                      {earning !== undefined && <span>Your earning: <Price kobo={earning} className="font-semibold" /></span>}
                    </span>
                  </Link>
                </li>
              );
            })}
          </ul>
        )}
      {(orders.data?.length ?? 0) >= MOST_ORDERS && <p className="text-sm text-muted">These are the newest {MOST_ORDERS}.</p>}
    </div>
  );
}
