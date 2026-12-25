"use client";

import { formatDateTime, formatNaira, formatWhen, type Order } from "@gudmeal/api-client";
import { Badge, Button, Card, ErrorState, Skeleton, StatusBadge } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { Phone, TriangleAlert } from "lucide-react";
import { use, useState } from "react";
import { AlertCard, IncidentDialog } from "@/components/alerts";
import { TryingAgain } from "@/components/trying-again";
import { useApi } from "@/lib/api";
import { SAYS_SO } from "@/lib/asking";
import { useCan } from "@/lib/can";
import { Timeline, ToldCustomer } from "./history";
import { MoveCard } from "./move-card";
import { RiderCard } from "./rider-card";

export default function OrderDetail({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const api = useApi();
  const can = useCan();
  const d = useQuery({ queryKey: ["admin-order", id], queryFn: () => api.admin.order(id), refetchInterval: 15_000, ...SAYS_SO });
  const [reporting, setReporting] = useState(false);

  if (d.isLoading) return <Skeleton className="h-96" />;
  if (!d.data) return <ErrorState message={d.error?.message ?? "Not found"} onRetry={() => d.refetch()} />;
  const { order: o, events, moves = [], offers, rider_actions: riderActions, alerts = [], notices, payments, ledger } = d.data;
  const s = o.settlement;

  return (
    <div className="space-y-6">
      {d.isError && <TryingAgain what="This order" />}
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="font-display text-3xl">Order #{o.short_code}</h1>
        <StatusBadge status={o.status} />
        {o.late && <Badge tone="danger"><TriangleAlert className="size-3" aria-hidden="true" /> Late</Badge>}
        <Badge>{o.channel}</Badge>
        {can("support:manage") && <Button variant="outline" className="ml-auto min-h-11" onClick={() => setReporting(true)}>Open an incident</Button>}
      </div>
      {o.cancellation && <p className="break-words rounded-md bg-surface-muted p-3 text-sm font-semibold">{o.cancellation.text}</p>}
      {alerts.length > 0 && (
        <section aria-label="Alerts about this order" className="grid grid-cols-1 items-start gap-3 lg:grid-cols-2">{alerts.map((a) => <AlertCard key={a.id} alert={a} />)}</section>
      )}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card className="space-y-2 break-words p-5 text-sm">
          <h2 className="font-semibold">Order</h2>
          <p>{o.restaurant_name} → {o.customer_name ?? `customer ${o.customer_id.slice(0, 8)}`}</p>
          {o.customer_phone && (
            <a href={`tel:${o.customer_phone}`} className="inline-flex min-h-11 items-center gap-1 font-semibold text-primary-strong">
              <Phone className="size-4 shrink-0" aria-hidden="true" /> Call the customer: {o.customer_phone}
            </a>
          )}
          {!!o.allergy_notes?.length && <p className="font-semibold text-danger">Allergies: {o.allergy_notes.join(" · ")}</p>}
          {o.lines.map((l, i) => <p key={i}>{l.quantity}× {l.name} <span className="text-muted">{formatNaira(l.line_total_kobo)}</span></p>)}
          <p className="pt-2">Total <strong>{formatNaira(o.breakdown.total_kobo)}</strong> · refunded {formatNaira(o.refund_total_kobo)}</p>
          {o.scheduled_for && (
            <p>Scheduled for {formatDateTime(o.scheduled_for)}{o.status === "paid" ? ": it waits, and goes out in time for that" : ""}</p>
          )}
          {o.delivery_address && <p className="text-muted">{o.delivery_address.line1}, {o.delivery_address.area}</p>}
          {o.delivery_address?.instructions && <p className="text-muted">“{o.delivery_address.instructions}”</p>}
        </Card>
        <Times order={o} />
        <Card className="space-y-2 p-5 text-sm">
          <h2 className="font-semibold">Money split</h2>
          {s && <>
            <p>Commission ({(s.commission_bps / 100).toFixed(1)}%): {formatNaira(s.commission_kobo)}</p>
            <p>Shop earning: {formatNaira(s.restaurant_earning_kobo)}</p>
            <p>Rider pay: {formatNaira(s.rider_pay_kobo)}</p>
          </>}
          {payments?.map((p) => <p key={p.id}>Payment {p.reference}: <Badge tone={p.status === "succeeded" ? "success" : "warning"}>{p.status}</Badge></p>)}
        </Card>
      </div>

      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-2">
        {moves.length > 0 && <MoveCard order={o} moves={moves} />}
        {o.fulfillment === "delivery" && !o.waybill && <RiderCard order={o} offers={offers} actions={riderActions} />}
        {notices && <ToldCustomer notices={notices} />}
        {ledger && ( // only for those who may see the books
          <Card className="space-y-2 p-5 text-sm">
            <h2 className="font-semibold">Ledger entries</h2>
            {ledger.length ? ledger.map((e, i) => (
              <p key={i} className="flex justify-between gap-2 font-mono text-xs"><span className="min-w-0 break-all">{e.direction === "debit" ? "Dr" : "Cr"} {e.account}</span><span className="shrink-0">{formatNaira(e.amount_kobo)}</span></p>
            )) : <p className="text-muted">No postings yet</p>}
          </Card>
        )}
      </div>
      <Timeline events={events} />
      {reporting && <IncidentDialog order={o} onClose={() => setReporting(false)} />}
    </div>
  );
}

/** When things happened, and when they should have. */
function Times({ order: o }: { order: Order }) {
  const later = o.prep_minutes != null && o.prep_promised_minutes != null && o.prep_minutes !== o.prep_promised_minutes;
  const times: [what: string, at: string | null | undefined, more?: string][] = [
    ["Placed", o.created_at], ["The shop got it", o.submitted_at], ["The shop accepted", o.accepted_at],
    ["Should be ready", o.ready_by, later ? `${o.prep_minutes} minutes, first it was ${o.prep_promised_minutes}` : undefined],
    ["Ready", o.ready_at], ["The rider took it", o.rider_assigned_at], ["The rider was at the pickup", o.arrived_at_shop_at],
    ["Collected", o.picked_up_at], ["The rider was at the door", o.arrived_at_door_at], ["Delivered", o.delivered_at],
    ["Promised for", o.promised_delivery_at], ["The customer was told", o.told_delivery_at], ["We expect it", o.delivered_at ? null : o.estimated_delivery_at],
  ];
  return (
    <Card className="p-5 text-sm">
      <h2 className="mb-2 font-semibold">Times</h2>
      <dl className="space-y-1">
        {times.map(([what, at, more]) => at && (
          <div key={what} className="flex justify-between gap-3">
            <dt className="text-muted">{what}</dt>
            <dd className="text-right tabular-nums"><span className="whitespace-nowrap">{formatWhen(at)}</span>{more && <span className="block text-xs text-muted">{more}</span>}</dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}
