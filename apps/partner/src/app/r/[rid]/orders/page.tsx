"use client";

import type { Order } from "@gudmeal/api-client";
import { Badge, EmptyState, ErrorState, Price, Skeleton } from "@gudmeal/ui";
import { BellRing, Bike, ChefHat, PackageCheck, X } from "lucide-react";
import { use, useEffect, useRef, useState } from "react";
import { useShopOrders } from "@/lib/orders";
import { useStored } from "@/lib/stored";
import { OrderCard } from "./order-card";

/** Being made, also when its rider is known already. */
const unfinished = (o: Order) => ["restaurant_accepted", "preparing"].includes(o.status) || (o.status === "rider_assigned" && !o.ready_at);
/** `due`: what the column is sorted by, the most pressing first. */
const COLUMNS: { title: string; icon: typeof BellRing; has: (o: Order) => boolean; due?: (o: Order) => string | null | undefined }[] = [
  { title: "New", icon: BellRing, has: (o) => o.status === "submitted_to_restaurant", due: (o) => o.accept_by },
  { title: "Preparing", icon: ChefHat, has: unfinished, due: (o) => o.ready_by },
  { title: "Ready / awaiting rider", icon: Bike, has: (o) => o.status === "ready_for_pickup" || (o.status === "rider_assigned" && !unfinished(o)) },
  // The rider has it: shown until it is delivered (docs/adr/0028-business-branches-and-split-payments.md).
  { title: "Picked up", icon: PackageCheck, has: (o) => ["picked_up", "in_transit"].includes(o.status) },
];
const time = (at: string | null | undefined) => (at ? Date.parse(at) : Number.MAX_SAFE_INTEGER);

export default function OrdersBoard({ params }: { params: Promise<{ rid: string }> }) {
  const { rid } = use(params);
  const orders = useShopOrders(rid); // the bell, on every page, asks for them again and again
  const list = orders.data ?? [];
  const seen = useRef<Set<string> | null>(null);
  const [arrived, setArrived] = useState<Order | null>(null);
  /** What was ticked while packing, by order: still there when the shop comes back from another page. */
  const [ticks, setTicks] = useStored<Record<string, number[]>>(`gudmeal.partner-ticks.${rid}.v1`, {});

  // A note saying that the payment of a new order is in.
  useEffect(() => {
    if (!orders.data) return;
    const fresh = orders.data.filter((o) => o.status === "submitted_to_restaurant");
    const newcomer = seen.current ? fresh.find((o) => !seen.current!.has(o.id)) : undefined;
    if (newcomer) setArrived(newcomer);
    seen.current = new Set(fresh.map((o) => o.id));
  }, [orders.data]);

  if (orders.isLoading) return <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-80" />)}</div>;
  // Without a connection the shop goes on with the orders it has.
  if (!orders.data) return <ErrorState message={orders.error?.message ?? "Unavailable"} onRetry={() => orders.refetch()} />;

  const tick = (order: Order, line: number, done: boolean) => setTicks((old) => ({
    ...Object.fromEntries(Object.entries(old).filter(([id]) => list.some((o) => o.id === id))),
    [order.id]: [...(old[order.id] ?? []).filter((i) => i !== line), ...(done ? [line] : [])].sort((a, b) => a - b),
  }));

  return (
    <div className="space-y-4">
      <div role="status" aria-live="polite">
        {arrived && (
          <div className="flex items-start justify-between gap-3 rounded-lg border border-border bg-secondary-soft p-3 text-sm">
            <p>
              <strong>Payment received</strong> for #{arrived.short_code}
              {arrived.payment.split_to_business_kobo
                ? <>: <Price kobo={arrived.payment.split_to_business_kobo} className="font-semibold" /> is on its way to your bank account (Paystack)</>
                : ""}
              . Confirm the order to start.
            </p>
            <button type="button" onClick={() => setArrived(null)} aria-label="Dismiss" className="-m-2 grid size-11 shrink-0 place-items-center rounded text-muted hover:text-text">
              <X className="size-4" aria-hidden="true" />
            </button>
          </div>
        )}
      </div>
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        {COLUMNS.map(({ title, icon: Icon, has, due }) => {
          const here = list.filter(has);
          if (due) here.sort((a, b) => time(due(a)) - time(due(b)));
          return (
            <section key={title} className="min-w-0 space-y-3 rounded-lg bg-surface-muted p-3" aria-label={title}>
              <h2 className="flex items-center gap-2 px-1 text-sm font-semibold"><Icon className="size-4" aria-hidden="true" /> {title}
                <Badge tone={title === "New" && here.length ? "progress" : "neutral"}>{here.length}</Badge></h2>
              {here.length === 0 ? <p className="px-1 py-6 text-center text-sm text-muted">Nothing here</p>
                : here.map((o) => (
                  <OrderCard key={o.id} order={o} rid={rid} asOf={orders.dataUpdatedAt} ticked={ticks[o.id] ?? []}
                    onTick={(line, done) => tick(o, line, done)} />
                ))}
            </section>
          );
        })}
        {list.length === 0 && (
          <div className="md:col-span-2 xl:col-span-4"><EmptyState title="No active orders" body="New orders appear here at once. They also ring while you are on your other pages." /></div>
        )}
      </div>
    </div>
  );
}
