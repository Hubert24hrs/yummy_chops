"use client";

import { formatDateTime, formatNaira, ORDER_STATUS, type Order, type OrderSummary } from "@gudmeal/api-client";
import { Badge, Button, ErrorState, Price, Skeleton, cn } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { CircleHelp, Package, Receipt, ShoppingBag, ShoppingCart, Truck } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { OrderAgainButton } from "@/components/order-again-button";
import { ArrivalTime, Problem, StaleNote } from "@/components/order-parts";
import { RequireAuth } from "@/components/require-auth";
import { EmptyBlock } from "@/components/storefront";
import { useApi } from "@/lib/api";
import { useCart } from "@/lib/cart";
import { arrival, isInProgress, openQuestions, orderTitle, wantedTime } from "@/lib/orders";
import { SERVICE_NAMES as SERVICE, serviceCopy } from "@/lib/services";

/** How often the list looks again while an order is in progress: its status moves on by itself. */
const ORDERS_REFRESH_MS = 10_000;
const LATEST = 50;
const MOST = 100; // that the server gives

export default function OrdersPage() {
  return <RequireAuth><Orders /></RequireAuth>;
}

function Orders() {
  const api = useApi();
  const [tab, setTab] = useState<"progress" | "history">("progress");
  // Always read again when the page opens and when the customer comes back to the tab (an empty answer from before
  // paying was kept), and every 10 s while an order is in progress. Also without a connection ("always"): the page then
  // says so.
  const orders = useQuery({
    queryKey: ["orders"], queryFn: () => api.orders.list(LATEST), networkMode: "always", refetchOnReconnect: true,
    staleTime: 0, refetchOnMount: "always", refetchOnWindowFocus: true,
    refetchInterval: (q) => (q.state.data?.some(isInProgress) ? ORDERS_REFRESH_MS : false),
  });
  // The ones before them, only when somebody asks: they don't change any more, so they are read once.
  const older = useQuery({ queryKey: ["orders", "older"], queryFn: () => api.orders.list(MOST), networkMode: "always", enabled: false });
  const summary = useQuery({
    queryKey: ["order-summary"], queryFn: () => api.orders.summary(), staleTime: 0, refetchOnMount: "always", refetchOnWindowFocus: true,
  });
  const { cart, shops, count, subtotalKobo } = useCart();
  const latest = orders.data ?? [];
  const known = tab === "progress" ? latest : [...latest, ...(older.data ?? []).filter((o) => !latest.some((l) => l.id === o.id))];
  const list = known.filter((o) => isInProgress(o) === (tab === "progress"));

  return (
    <div className="container-page max-w-3xl pb-28 pt-6 md:pb-12">
      <h1 className="text-4xl font-black tracking-tight">Orders</h1>
      <div role="tablist" aria-label="Orders" className="mt-4 grid grid-cols-2 border-b border-border">
        {(["progress", "history"] as const).map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
            className={cn("min-h-11 pb-3 font-semibold", tab === t ? "border-b-[3px] border-text" : "text-muted")}>
            {t === "progress" ? "In progress" : "History"}
          </button>
        ))}
      </div>

      <div className="mt-5 space-y-3">
        {tab === "history" && summary.data && summary.data.orders_count > 0 && <SpendCard s={summary.data} />}
        {orders.data && orders.error && <StaleNote error={orders.error} since={orders.dataUpdatedAt} onRetry={() => orders.refetch()} />}
        {orders.isLoading ? <Skeleton className="h-40" /> : orders.error && !orders.data ? (
          <ErrorState message={orders.error.message} onRetry={() => orders.refetch()} />
        ) : list.length === 0 ? (
          tab === "progress"
            ? <EmptyBlock icon={<ShoppingBag className="size-8" aria-hidden="true" />} title="Track your orders" body="Your ongoing orders will be listed here" />
            : <EmptyBlock icon={<Receipt className="size-8" aria-hidden="true" />} title="No past orders yet" body="Completed, cancelled and refunded orders appear here" />
        ) : (
          <ul className="space-y-3">{list.map((o) => <OrderRow key={o.id} o={o} />)}</ul>
        )}
        {tab === "history" && latest.length === LATEST && !older.data && (
          <div className="space-y-2 text-center">
            <Problem error={older.isFetching ? null : older.error} />
            <Button variant="outline" className="min-h-11" loading={older.isFetching} onClick={() => older.refetch()}>Show older orders</Button>
          </div>
        )}
        {tab === "history" && older.data?.length === MOST && <p className="text-center text-sm text-muted">These are your last {MOST} orders.</p>}
      </div>

      {tab === "progress" && (
        <>
          <h2 className="mb-3 mt-8 text-2xl font-extrabold">Continue your order</h2>
          {cart.items.length === 0 ? (
            <EmptyBlock icon={<ShoppingCart className="size-8" aria-hidden="true" />} title="No carts yet" body="Add items from stores to create new carts" />
          ) : (
            <Link href="/cart" className="flex flex-wrap items-center gap-3 rounded-2xl border border-border p-4 hover:border-primary">
              <ShoppingCart className="size-6 shrink-0 text-primary" aria-hidden="true" />
              <span className="min-w-0 flex-1 basis-24">
                <span className="block font-bold">{shops.map((sh) => sh.restaurant_name).join(", ")}</span>
                <span className="text-sm text-muted">{count === 1 ? "1 item" : `${count} items`} · {formatNaira(subtotalKobo)}</span>
              </span>
              <span className="rounded-full bg-primary px-4 py-2 text-sm font-bold text-on-primary">Checkout</span>
            </Link>
          )}
        </>
      )}
    </div>
  );
}

function SpendCard({ s }: { s: OrderSummary }) {
  return (
    <div className="rounded-2xl bg-gradient-to-b from-[#F25C22] to-primary p-5 text-white">
      <p className="font-semibold">You’ve spent</p>
      <p className="text-4xl font-black">{formatNaira(s.total_spent_kobo)}</p>
      <p className="text-sm">{s.orders_count === 1 ? "1 paid order" : `${s.orders_count} paid orders`} · {formatNaira(s.this_month_spent_kobo)} this month</p>
      <div className="mt-3 flex flex-wrap gap-2">
        {Object.entries(s.by_vertical).filter(([, v]) => v.orders > 0).map(([k, v]) => (
          <span key={k} className="rounded-full bg-white/25 px-3 py-1 text-sm font-bold">{SERVICE[k] ?? k}: {formatNaira(v.spent_kobo)}</span>
        ))}
      </div>
      {s.refunded_kobo > 0 && <p className="mt-2 text-sm">Refunded: {formatNaira(s.refunded_kobo)}</p>}
    </div>
  );
}

function OrderRow({ o }: { o: Order }) {
  const parcel = o.vertical === "parcel" ? o.parcel : null;
  const waybill = o.waybill ?? null;
  const wanted = wantedTime(o);
  const Icon = waybill ? Truck : parcel ? Package : serviceCopy(o.vertical).icon;
  return (
    <li className="rounded-2xl border border-border bg-surface hover:border-primary">
      <Link href={`/orders/${o.id}`} className="flex flex-wrap gap-4 p-4">
        <span className="grid size-11 shrink-0 place-items-center rounded-full bg-primary-soft text-primary"><Icon className="size-5" aria-hidden="true" /></span>
        <div className="min-w-0 flex-1 basis-36 space-y-1">
          <div className="flex flex-wrap items-start justify-between gap-x-3">
            <p className="min-w-0 flex-1 basis-28 break-words font-bold">{orderTitle(o)}</p>
            <Price kobo={o.breakdown.total_kobo} className="shrink-0 text-sm font-semibold" />
          </div>
          <p className="truncate text-sm text-muted">
            {waybill
              ? `${waybill.origin_city_name} → ${waybill.destination_city_name} · ${waybill.tracking_code ?? ""}`
              : parcel
                ? `${parcel.pickup.area ?? parcel.pickup.line1} → ${parcel.dropoff.area ?? parcel.dropoff.line1}`
                : o.lines.map((l) => `${l.quantity}× ${l.name}`).join(", ")}
          </p>
          <div className="flex flex-wrap gap-2">
            {openQuestions(o).length > 0 && <Badge tone="danger"><CircleHelp className="size-3.5 shrink-0" aria-hidden="true" /> Please choose</Badge>}
            <Badge tone={ORDER_STATUS[o.status].tone}>{o.progress.label}</Badge>
          </div>
          {wanted && <p className="text-sm">For {wanted}</p>}
          {arrival(o) && <p className="text-sm"><ArrivalTime order={o} /></p>}
          {o.cancellation && <p className="text-sm text-muted">{o.cancellation.text}</p>}
          <p className="text-xs text-muted">#{o.short_code} · {formatDateTime(o.created_at)}</p>
        </div>
      </Link>
      {o.actions?.reorder && <div className="px-4 pb-4"><OrderAgainButton order={o} /></div>}
    </li>
  );
}
