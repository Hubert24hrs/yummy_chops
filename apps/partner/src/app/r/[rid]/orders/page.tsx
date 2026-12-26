"use client";

import type { Order } from "@gudmeal/api-client";
import { Badge, EmptyState, ErrorState, Price, Skeleton } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { BellRing, Bike, ChefHat, PackageCheck, X } from "lucide-react";
import Link from "next/link";
import { use, useEffect, useRef, useState } from "react";
import { useApi } from "@/lib/api";
import { branchLine } from "@/lib/branch";
import { linesKey, useShopOrders } from "@/lib/orders";
import { useMyShops } from "@/lib/shops";
import { useStored } from "@/lib/stored";
import { OrderCard, cardId } from "./order-card";

/** Being made, also when its rider is known already. */
const unfinished = (o: Order) => ["restaurant_accepted", "preparing"].includes(o.status) || (o.status === "rider_assigned" && !o.ready_at);
/** `due`: what the column is sorted by, the most pressing first. */
const COLUMNS: { title: string; icon: typeof BellRing; has: (o: Order) => boolean; due?: (o: Order) => string | null | undefined }[] = [
  { title: "New", icon: BellRing, has: (o) => o.status === "submitted_to_restaurant", due: (o) => o.accept_by },
  { title: "Preparing", icon: ChefHat, has: unfinished, due: (o) => o.ready_by },
  // Also the orders that customers come for themselves.
  { title: "Ready / awaiting rider or customer", icon: Bike, has: (o) => o.status === "ready_for_pickup" || (o.status === "rider_assigned" && !unfinished(o)) },
  // The rider has it: shown until it is delivered (docs/adr/0028-business-branches-and-split-payments.md).
  { title: "Picked up", icon: PackageCheck, has: (o) => ["picked_up", "in_transit"].includes(o.status) },
];
const time = (at: string | null | undefined) => (at ? Date.parse(at) : Number.MAX_SAFE_INTEGER);

/** `?order=`: the order that a notice or a complaint is about. */
export default function OrdersBoard({ params, searchParams }: { params: Promise<{ rid: string }>; searchParams: Promise<{ order?: string | string[] }> }) {
  const { rid } = use(params);
  const [wanted] = [use(searchParams).order].flat();
  const orders = useShopOrders(rid); // the bell, on every page, asks for them again and again
  const list = orders.data ?? [];
  const seen = useRef<Set<string> | null>(null);
  const [arrived, setArrived] = useState<string | null>(null);
  /** What was ticked while packing, by order: still there when the shop comes back from another page. The ticks go by the
   * place of a line, so they are over when the lines change. */
  const [ticks, setTicks] = useStored<Record<string, { of: string; lines: number[] }>>(`gudmeal.partner-ticks.${rid}.v2`, {});
  const ticked = (all: typeof ticks, order: Order) => (all[order.id]?.of === linesKey(order) ? all[order.id]!.lines : []);

  // A note saying that the payment of a new order is in.
  useEffect(() => {
    if (!orders.data) return;
    const fresh = orders.data.filter((o) => o.status === "submitted_to_restaurant");
    const newcomer = seen.current ? fresh.find((o) => !seen.current!.has(o.id)) : undefined;
    if (newcomer) setArrived(newcomer.id);
    seen.current = new Set(fresh.map((o) => o.id));
  }, [orders.data]);
  // It asks to confirm the order, so it is only there while that can be done.
  const news = list.find((o) => o.id === arrived && o.status === "submitted_to_restaurant");

  const onBoard = !!wanted && list.some((o) => o.id === wanted);
  useEffect(() => {
    if (onBoard) document.getElementById(cardId(wanted))?.focus(); // it scrolls there too
  }, [onBoard, wanted]);

  if (orders.isLoading) return <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-80" />)}</div>;
  // Without a connection the shop goes on with the orders it has.
  if (!orders.data) return <ErrorState message={orders.error?.message ?? "Unavailable"} onRetry={() => orders.refetch()} />;

  const tick = (order: Order, line: number, done: boolean) => setTicks((old) => ({
    ...Object.fromEntries(Object.entries(old).filter(([id]) => list.some((o) => o.id === id))),
    [order.id]: { of: linesKey(order), lines: [...ticked(old, order).filter((i) => i !== line), ...(done ? [line] : [])].sort((a, b) => a - b) },
  }));

  return (
    <div className="space-y-4">
      <div role="status" aria-live="polite">
        {news && (
          <div className="flex items-start justify-between gap-3 rounded-lg border border-border bg-secondary-soft p-3 text-sm">
            <p>
              <strong>Payment received</strong> for #{news.short_code}
              {news.payment.split_to_business_kobo
                ? <>: <Price kobo={news.payment.split_to_business_kobo} className="font-semibold" /> is on its way to your bank account (Paystack)</>
                : ""}
              . Confirm the order to start.
            </p>
            <button type="button" onClick={() => setArrived(null)} aria-label="Dismiss" className="-m-2 grid size-11 shrink-0 place-items-center rounded text-muted hover:text-text">
              <X className="size-4" aria-hidden="true" />
            </button>
          </div>
        )}
      </div>
      {wanted && !onBoard && <OtherOrder key={wanted} id={wanted} rid={rid} />}
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        {COLUMNS.map(({ title, icon: Icon, has, due }) => {
          const here = list.filter(has);
          if (due) here.sort((a, b) => time(due(a)) - time(due(b)));
          return (
            <section key={title} className="min-w-0 space-y-3 rounded-lg bg-surface-muted p-3" aria-label={title}>
              <h2 className="flex items-center gap-2 px-1 text-sm font-semibold"><Icon className="size-4 shrink-0" aria-hidden="true" /> {title}
                <Badge tone={title === "New" && here.length ? "progress" : "neutral"}>{here.length}</Badge></h2>
              {here.length === 0 ? <p className="px-1 py-6 text-center text-sm text-muted">Nothing here</p>
                : here.map((o) => (
                  <OrderCard key={o.id} order={o} rid={rid} asOf={orders.dataUpdatedAt} wanted={o.id === wanted} ticked={ticked(ticks, o)}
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

/** A notice or a complaint is about an order that is not on the board, mostly because it is over: how it ended. */
function OtherOrder({ id, rid }: { id: string; rid: string }) {
  const api = useApi();
  const order = useQuery({ queryKey: ["order", id], queryFn: () => api.orders.get(id) });
  // A request to our team can be about any shop of this person. Only the order's own board keeps up with it, and can change it.
  const at = order.data?.restaurant_id;
  const other = useMyShops().data?.find((m) => m.restaurant.id === at && at !== rid)?.restaurant;
  return (
    <section aria-label="The order you opened" className="max-w-md space-y-2">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-sm font-semibold">The order you opened</h2>
        <Link href={`/r/${rid}/orders`} className="flex min-h-11 items-center px-2 text-sm font-semibold text-primary-strong underline">Close</Link>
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
