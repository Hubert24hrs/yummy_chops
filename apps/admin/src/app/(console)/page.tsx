"use client";

import { type Analytics, formatDayLabel, formatNaira, ORDER_STATUS, type OrderStatus, type Overview as Numbers } from "@gudmeal/api-client";
import { Badge, BarChart, Card, ErrorState, Skeleton, Stat, cn } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { howLong, OpenAlerts, useAlerts } from "@/components/alerts";
import { TryingAgain } from "@/components/trying-again";
import { useApi } from "@/lib/api";
import { READ_ONCE, SAYS_SO } from "@/lib/asking";
import { useCan } from "@/lib/can";
import { count } from "@/lib/words";

const AVERAGES = [
  ["accept_minutes", "Shop answers after"], ["prep_minutes", "Order is ready after"], ["find_rider_minutes", "Rider is found after"],
  ["delivery_minutes", "Order is at the door after"],
] as const;
const SALES = [["gross_sales_kobo", "Sales of the shops"], ["commission_kobo", "Our commission"], ["average_order_kobo", "Average of a completed order"]] as const;
const LIFE = Object.keys(ORDER_STATUS);

export default function Overview() {
  const api = useApi();
  const can = useCan();
  const o = useQuery({ queryKey: ["overview"], queryFn: () => api.admin.overview(), refetchInterval: 15_000, ...SAYS_SO });
  const statistics = can("analytics:read"); // customer care sees the day's orders, not these
  const a = useQuery({ queryKey: ["analytics", 14], queryFn: () => api.admin.analytics(14), enabled: statistics, ...READ_ONCE });
  const alerts = useAlerts();
  if (!o.data) {
    return (
      <div className="space-y-6">
        {o.isLoading ? <Skeleton className="h-96" /> : <ErrorState message={o.error?.message ?? "Unavailable"} onRetry={() => o.refetch()} />}
        {/* They ring, whatever became of the numbers. The key: what somebody types there stays when the numbers arrive. */}
        <div key="alerts"><OpenAlerts /></div>
      </div>
    );
  }
  const d = o.data;
  const failedRefunds = d.failed_refunds ?? 0;
  const failedPayments = d.payments_last_hour?.failed ?? 0;
  const overdue = d.overdue_tickets ?? 0;
  const lists = ([
    ["/applications", count(d.pending_applications, "application"), "applications:review"], ["/support", count(d.open_tickets, "open request"), "support:manage"],
    ["/refunds", count(d.pending_refunds, "refund to review", "refunds to review"), "refunds:request"],
  ] as const).filter(([, , needs]) => can(needs));
  const { urgent, high, normal } = alerts.data?.counts ?? { urgent: 0, high: 0, normal: 0 };
  return (
    <div className="space-y-6">
      {o.isError && <TryingAgain what="The numbers on this page" />}
      <div className="flex flex-wrap items-end justify-between gap-2">
        <h1 className="font-display text-3xl">Real-time overview</h1>
        <p className="text-xs text-muted">Auto-refreshes every 15s</p>
      </div>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Orders today" value={d.orders_today} hint={`${d.active_orders} in progress`} />
        <Stat label="GMV today" value={formatNaira(d.gmv_today_kobo)} hint={`Platform revenue ${formatNaira(d.platform_revenue_today_kobo)}`} />
        <Stat label="Riders online" value={d.riders_online} hint={`${d.riders_busy} on a delivery`} />
        {alerts.allowed
          ? <Stat label="Open alerts" value={alerts.data ? urgent + high + normal : "—"} tone={urgent + high ? "danger" : undefined}
            hint={alerts.data && `${urgent} urgent · ${high} high · ${normal} normal`} />
          : <Stat label="Needs attention" value={d.flagged_payments + d.pending_refunds + failedRefunds} tone={d.flagged_payments + failedRefunds ? "danger" : undefined}
            hint={`${count(d.flagged_payments, "flagged payment")} · ${count(d.pending_refunds + failedRefunds, "refund")}`} />}
      </div>
      <div key="alerts" className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
        <OpenAlerts />
        <div className="space-y-4">
          {d.active_by_status && (
            <Card className="p-5">
              <h2 className="mb-3 font-semibold">Orders in progress</h2>
              <ByStatus orders={d.active_by_status} empty="No order is in progress." />
            </Card>
          )}
          {d.waiting_for_rider && (
            <Card className="space-y-3 p-5">
              <h2 className="font-semibold">Waiting for a rider</h2>
              {d.waiting_for_rider.length === 0 && <p className="text-sm text-muted">No order is waiting for a rider.</p>}
              {d.waiting_for_rider.map((w) => <WaitingOrder key={w.order_id} order={w} now={d.as_of} />)}
            </Card>
          )}
          {d.averages_today && (
            <Card className="p-5">
              <h2 className="mb-3 font-semibold">Averages today</h2>
              <dl className="space-y-1 text-sm">
                {AVERAGES.map(([key, label]) => {
                  const minutes = d.averages_today?.[key];
                  return (
                    <div key={key} className="flex justify-between gap-3">
                      <dt>{label}</dt><dd className="whitespace-nowrap font-semibold tabular-nums">{minutes == null ? "—" : `${minutes} min`}</dd>
                    </div>
                  );
                })}
              </dl>
            </Card>
          )}
        </div>
      </div>
      <div className="grid gap-4 lg:grid-cols-[1.4fr_1fr]">
        {statistics && (
          <Card className="p-5">
            <h2 className="mb-4 font-semibold">Completed orders · last 14 days</h2>
            {a.isError && a.data && <TryingAgain what="These figures" />}
            {!a.data ? (
              a.isFetching ? <Skeleton className="h-40" /> : <ErrorState message={a.error?.message ?? "Unavailable"} onRetry={() => a.refetch()} />
            ) : (
              <>
                <BarChart label="Completed orders per day" data={a.data.series.map((s) => ({ label: formatDayLabel(s.date), value: s.orders }))} />
                <p className="mt-3 text-xs text-muted">Forecast next 7 days: <strong>{a.data.forecast_next_7_days_orders}</strong> orders</p>
                <Sales of={a.data} />
              </>
            )}
          </Card>
        )}
        <Card className="space-y-3 p-5">
          <h2 className="font-semibold">Payments, refunds and requests</h2>
          {d.flagged_payments === 0 && failedRefunds === 0 && failedPayments === 0 && <p className="text-sm text-muted">No payment and no refund went wrong.</p>}
          {d.flagged_payments > 0 && <ToPayments status="flagged" bad>{count(d.flagged_payments, "flagged payment")}</ToPayments>}
          {d.payments_last_hour && failedPayments > 0 && <FailedPayments of={d.payments_last_hour} />}
          {failedRefunds > 0 && (
            <p className="text-sm font-semibold text-danger">
              {failedRefunds === 1 ? "1 refund did not go through: the customer is still waiting for it" : `${failedRefunds} refunds did not go through: the customers are still waiting for them`} →{" "}
              <Link href="/refunds?status=failed" className="underline">failed</Link> or{" "}
              <Link href="/refunds?status=needs_attention" className="underline">needs attention</Link>
            </p>
          )}
          {overdue > 0 && can("support:manage") && (
            <Link href="/support?show=overdue" className="flex min-h-11 items-center text-sm font-semibold text-danger">{overdue === 1 ? "1 request is" : `${overdue} requests are`} not answered or solved in time → review</Link>
          )}
          <div className="flex flex-wrap gap-2 pt-2 text-sm">
            {lists.map(([href, name]) => <Link key={href} href={href} className="inline-flex min-h-11 items-center rounded-full bg-surface-muted px-4">{name}</Link>)}
          </div>
        </Card>
      </div>
      <Card className="p-5">
        <h2 className="mb-3 font-semibold">Today by status</h2>
        <ByStatus orders={d.orders_by_status} empty="No orders yet today." />
      </Card>
    </div>
  );
}

/** Some payments always fail: a card without money, a code typed wrong. When half of several do, it may be the payment provider. */
function FailedPayments({ of: { started, failed } }: { of: NonNullable<Numbers["payments_last_hour"]> }) {
  const trouble = failed >= 3 && failed * 2 >= started;
  return (
    <ToPayments status="failed" bad={trouble}>
      {`${failed} of ${started} payments started in the last hour failed${trouble ? ". A payment provider may be in trouble" : ""}`}
    </ToPayments>
  );
}

/** Something about payments, with a way to them for those who may open that page. */
function ToPayments({ status, bad, children }: { status: string; bad: boolean; children: string }) {
  const can = useCan();
  if (!can("payments:read")) return <p className={cn("text-sm font-semibold", bad && "text-danger")}>{children}</p>;
  return (
    <Link href={`/payments?status=${status}`} className={cn("flex min-h-11 items-center text-sm font-semibold", bad ? "text-danger" : "text-primary-strong")}>{children} → review</Link>
  );
}

/** What the shops sold in that time, and which of them sold the most. */
function Sales({ of }: { of: Analytics }) {
  const most = of.top_restaurants?.filter((shop) => shop.gross_kobo > 0) ?? []; // the server lists packages too
  return (
    <div className="mt-4 space-y-3 border-t border-border pt-4 text-sm">
      <dl className="space-y-1">
        {SALES.map(([key, label]) => (
          <div key={key} className="flex justify-between gap-3">
            <dt>{label}</dt><dd className="whitespace-nowrap font-semibold tabular-nums">{formatNaira(of[key])}</dd>
          </div>
        ))}
      </dl>
      {most.length > 0 && <>
        <h3 className="font-semibold">Shops with the most sales</h3>
        <ol className="space-y-1">
          {most.map((shop) => (
            <li key={shop.name} className="flex justify-between gap-3">
              <span className="min-w-0 break-words">{shop.name}</span><span className="whitespace-nowrap font-semibold tabular-nums">{formatNaira(shop.gross_kobo)}</span>
            </li>
          ))}
        </ol>
      </>}
      <p className="text-xs text-muted">Sales are the things that were sold, without delivery and fees. Packages are not part of the sales or the average.</p>
    </div>
  );
}

/** How many orders are in each status, in the order they go through them. */
function ByStatus({ orders, empty }: { orders: Record<string, number>; empty: string }) {
  const counts = Object.entries(orders).sort(([a], [b]) => LIFE.indexOf(a) - LIFE.indexOf(b));
  if (counts.length === 0) return <p className="text-sm text-muted">{empty}</p>;
  return (
    <div className="flex flex-wrap gap-2">
      {counts.map(([status, n]) => (
        <Link key={status} href={`/orders?status=${status}`} className="inline-flex min-h-11 items-center gap-1 rounded-full border border-border px-4 text-sm hover:border-primary">
          {ORDER_STATUS[status as OrderStatus]?.label ?? status}: <strong>{n}</strong>
        </Link>
      ))}
    </div>
  );
}

function WaitingOrder({ order, now }: { order: NonNullable<Numbers["waiting_for_rider"]>[number]; now: string }) {
  const minutes = order.since ? Math.max(0, Math.floor((Date.parse(now) - Date.parse(order.since)) / 60_000)) : null;
  return (
    <Link href={`/orders/${order.order_id}`} className="flex min-h-11 flex-wrap items-center justify-between gap-2 rounded-md border border-border p-2 text-sm hover:border-primary">
      <span className="min-w-0 break-words"><strong>#{order.code}</strong> {order.shop}</span>
      <span className="flex items-center gap-2 text-xs text-muted">
        {order.rounds > 0 && `${order.rounds === 1 ? "1 search" : `${order.rounds} searches`} found nobody`}
        {minutes !== null && <Badge tone="warning" className="shrink-0">{howLong(minutes)}</Badge>}
      </span>
    </Link>
  );
}
