"use client";

import { formatDateTime, formatNaira, formatWhen, ORDER_STATUS, type Order, type OrderMove, type Refund, type Tone } from "@gudmeal/api-client";
import { Badge, Button, Card, ErrorState, Skeleton, StatusBadge } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { Phone, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { use, useState, type ReactNode } from "react";
import { AlertCard, IncidentDialog } from "@/components/alerts";
import { CantOpen } from "@/components/cant-open";
import { CountsForShop } from "@/components/counts-for-shop";
import { LONG_LABEL } from "@/components/dialog";
import { PrivateFile } from "@/components/private-file";
import { RefundDialog, type RefundWish } from "@/components/refund-dialog";
import { TryingAgain } from "@/components/trying-again";
import { useApi } from "@/lib/api";
import { SAYS_SO } from "@/lib/asking";
import { useCan } from "@/lib/can";
import { ORDER_PAYMENT, PAYMENT_STATUS } from "@/lib/payments";
import { useReadAgain, useStep } from "@/lib/step";
import { usePageName } from "@/lib/title";
import { accountName, CHANNEL } from "@/lib/words";
import { Timeline, ToldCustomer } from "./history";
import { doorOf, Kind } from "./kind";
import { MoveCard } from "./move-card";
import { RefundsCard, RequestsCard } from "./refunds";
import { RiderCard, RidersAsked } from "./rider-card";
import { SoldOutCard } from "./sold-out";

export default function OrderDetail({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const api = useApi();
  const can = useCan();
  const d = useQuery({ queryKey: ["admin-order", id], queryFn: () => api.admin.order(id), refetchInterval: 15_000, ...SAYS_SO });
  usePageName(d.data && `Order ${d.data.order.short_code}`);
  const [reporting, setReporting] = useState(false);
  const [incident, setIncident] = useState(""); // the title of the one that was opened here
  const readAgain = useReadAgain();
  const [refunding, setRefunding] = useState<OrderMove | null>(null); // stays open when the order moves on meanwhile
  const refund = useStep(
    ({ words, ...wish }: RefundWish) => api.admin.transition(id, { to: "refund_pending", reason: words, ...wish }),
    async () => { await readAgain(); setRefunding(null); },
  );

  if (d.isLoading) return <Skeleton className="h-96" />;
  if (!d.data) return <CantOpen what="order" error={d.error} list={["/orders", "All orders"]} onRetry={() => d.refetch()} />;
  const { order: o, events, moves = [], offers = [], rider_actions: riderActions, alerts = [], notices, payments, refunds, ledger, requests } = d.data;
  const giveBack = moves.find((m) => m.to === "refund_pending");
  const steps = moves.filter((m) => m !== giveBack);
  const notRefunded = refunding ? null : refund.error; // while its dialog is open, that says it
  const fromShop = !o.parcel && !o.waybill;
  const customer = o.customer_name ?? "a customer without a name"; // a guest, or somebody who saved their account by phone
  const to = fromShop ? o.delivery_address : null;
  // Whom the rider calls: somebody else gets it, or the customer gave another number after the order.
  const atTheDoor = to?.contact_phone && !sameNumber(to.contact_phone, o.customer_phone) ? to.contact_phone : null;

  return (
    <div tabIndex={-1} className="space-y-6 outline-none">
      {d.isError && <TryingAgain what="This order" />}
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="font-display text-3xl">Order #{o.short_code}</h1>
        {o.waybill ? <Badge tone={ORDER_STATUS[o.status].tone}>{o.progress.label}</Badge> : <StatusBadge status={o.status} />}
        {o.late && <Badge tone="danger"><TriangleAlert className="size-3" aria-hidden="true" /> Late</Badge>}
        <Badge>{CHANNEL[o.channel] ?? o.channel}</Badge>
        {can("support:manage") && <Button variant="outline" className="ml-auto min-h-11" onClick={() => setReporting(true)}>Open an incident</Button>}
      </div>
      {incident && <p role="status" className="break-words text-sm font-semibold">The whole team sees your incident now: {incident}</p>}
      {o.cancellation && <p className="break-words rounded-md bg-surface-muted p-3 text-sm font-semibold">{o.cancellation.text}</p>}
      {alerts.length > 0 && (
        <section aria-label="Alerts about this order" className="grid grid-cols-1 items-start gap-3 lg:grid-cols-2">{alerts.map((a) => <AlertCard key={a.id} alert={a} />)}</section>
      )}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card className="space-y-2 break-words p-5 text-sm">
          <h2 className="font-semibold">Order</h2>
          {/* Whoever orders a package sends it: it goes to somebody else. */}
          <p>{o.restaurant_name}{fromShop ? " → " : ", ordered by "}{customer}</p>
          <Kind order={o} />
          <p className="flex flex-wrap gap-x-4 empty:hidden">
            {fromShop && can("restaurants:manage") && <About href={`/restaurants/${o.restaurant_id}`}>{o.restaurant_name}</About>}
            {can("users:read") && <About href={`/customers/${o.customer_id}`}>{o.customer_name ?? "the customer"}</About>}
            {o.rider_id && can("riders:manage") && <About href={`/riders/${o.rider_id}`}>{o.rider_name ?? "the rider"}</About>}
          </p>
          {o.customer_phone && <Call who="the customer" phone={o.customer_phone} />}
          {!!o.allergy_notes?.length && <p className="font-semibold text-danger">Allergies: {o.allergy_notes.join(" · ")}</p>}
          {o.lines.map((l, i) => <p key={i}>{l.quantity}× {l.name} <span className="text-muted">{formatNaira(l.line_total_kobo)}</span></p>)}
          <Total order={o} refunds={refunds} />
          {o.scheduled_for && (
            <p>Scheduled for {formatDateTime(o.scheduled_for)}{o.status === "paid" ? ": it waits, and goes out in time for that" : ""}</p>
          )}
          {to && <p className="text-muted">{[to.line1, to.area].filter(Boolean).join(", ")}</p>}
          {doorOf(to) && <p className="text-muted">{doorOf(to)}</p>}
          {to?.instructions && <p className="text-muted">“{to.instructions}”</p>}
          {atTheDoor && <Call who="whoever gets it" phone={atTheDoor} />}
        </Card>
        <Times order={o} />
        <Card className="space-y-2 p-5 text-sm">
          <h2 className="font-semibold">Money split</h2>
          <Split order={o} fromShop={fromShop} inBooks={!!ledger?.length} />
          {payments?.length
            ? payments.map((p) => <Paid key={p.id} reference={p.reference} {...PAYMENT_STATUS[p.status] ?? { label: p.status }} />)
            : !o.leg_of && <Paid reference={o.payment.reference} at={o.payment.paid_at} {...ORDER_PAYMENT[o.payment.status] ?? { label: o.payment.status }} />}
        </Card>
      </div>

      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-2">
        <SoldOutCard order={o} moves={moves} />
        {steps.length > 0 && <MoveCard order={o} moves={steps} />}
        {!!requests?.length && <RequestsCard requests={requests} />}
        {(giveBack || notRefunded) && (
          <Card className="space-y-3 p-5">
            <h2 className="font-semibold">Give money back</h2>
            <p className="text-sm text-muted">The refund rules say how much. Somebody who looks after the money has to agree before it goes back.</p>
            {notRefunded && <ErrorState message={notRefunded.message} />}
            {giveBack && (
              <Button variant="outline" className={LONG_LABEL} disabled={refund.busy} onClick={() => { refund.clear(); setRefunding(giveBack); }}>{giveBack.label}</Button>
            )}
          </Card>
        )}
        {!!refunds?.length && <RefundsCard refunds={refunds} />}
        {o.fulfillment === "delivery" && !o.waybill && <RiderCard order={o} actions={riderActions} />}
        {o.photo_at && (
          <Card className="space-y-3 p-5 text-sm">
            <h2 className="font-semibold">Photo at the door</h2>
            <p className="text-muted">The rider took it on {formatDateTime(o.photo_at)}.</p>
            <PrivateFile id={["door", o.id, o.photo_at]} load={() => api.admin.orderPhoto(o.id)} label="What the rider handed over at the door" />
          </Card>
        )}
        {notices && <ToldCustomer notices={notices} />}
        {fromShop && (o.submitted_at || o.accepted_at) && can("restaurants:manage") && (
          <Card className="space-y-2 p-5 text-sm">
            <h2 className="font-semibold">In the shop&apos;s figures</h2>
            <CountsForShop id={o.id} code={o.short_code} left={o.not_counted} label="Leave this order out of the shop's figures" />
          </Card>
        )}
        {ledger && ( // only for those who may see the books
          <Card id="ledger" className="space-y-2 p-5 text-sm">
            <h2 className="font-semibold">Ledger entries</h2>
            {ledger.length ? ledger.map((e, i) => (
              <p key={i} className="flex justify-between gap-2">
                <span className="min-w-0 break-words">
                  {e.direction === "debit" ? "Dr" : "Cr"} {accountName(e.account)}
                  <span className="block break-all font-mono text-xs text-muted">{e.account}</span>
                </span>
                <span className="shrink-0 tabular-nums">{formatNaira(e.amount_kobo)}</span>
              </p>
            )) : <p className="text-muted">No postings yet</p>}
          </Card>
        )}
      </div>
      <Timeline events={events} waybill={o.waybill} />
      <RidersAsked offers={offers} />
      {reporting && <IncidentDialog order={o} onOpened={({ title }) => setIncident(title)} onClose={() => setReporting(false)} />}
      {refunding && (
        <RefundDialog orderId={id} title={refunding.label} action={refunding.label} send={refund} noShop={!!(o.parcel || o.waybill)}
          words={{ label: "Reason (required)", hint: "Only our team reads it." }} onClose={() => setRefunding(null)} />
      )}
    </div>
  );
}

/** The price, and what went back of it. When something was sold out after it was paid, the total is the smaller one already, and
 * what went back for that is not in `refund_total_kobo`. */
function Total({ order: o, refunds = [] }: { order: Order; refunds?: Refund[] }) {
  const less = (o.changes ?? []).filter((c) => c.state === "removed" || c.state === "accepted").reduce((sum, c) => sum + c.refund_kobo, 0);
  const paidBack = refunds.filter((r) => r.reason_code === "item_removed" && r.status === "succeeded").reduce((sum, r) => sum + r.amount_kobo, 0);
  return (
    <p className="pt-2">
      Total <strong>{formatNaira(o.breakdown.total_kobo)}</strong>
      {less > 0 && ` (${formatNaira(less)} ${paidBack >= less ? "went" : "goes"} back for what was sold out)`}
      {o.refund_total_kobo > 0 && ` · refunded ${formatNaira(o.refund_total_kobo)}`}
    </p>
  );
}

const CALLED_OFF = ["cancelled", "refund_pending", "refunded", "partially_refunded"];

/** Who gets what of the price. When money goes back it is only what was planned: what the shop and the rider got then is in the
 * books. Nothing at all was planned of an order that nobody paid. */
function Split({ order: o, fromShop, inBooks }: { order: Order; fromShop: boolean; inBooks: boolean }) {
  const s = o.settlement;
  const calledOff = CALLED_OFF.includes(o.status) || o.refund_total_kobo > 0;
  if (!s || (calledOff && !["paid", "refunded", "partially_refunded"].includes(o.payment.status))) return null;
  return (
    <>
      {calledOff && <p className="font-semibold">{o.status === "refund_pending" ? "Planned before the refund" : "Planned before the money went back"}</p>}
      <div className={calledOff ? "space-y-2 text-muted" : "space-y-2"}>
        {fromShop && <>
          <p>Commission ({(s.commission_bps / 100).toFixed(1)}%): {formatNaira(s.commission_kobo)}</p>
          <p>Shop earning: {formatNaira(s.restaurant_earning_kobo)}</p>
        </>}
        <p>Rider pay: {formatNaira(s.rider_pay_kobo)}</p>
      </div>
      {calledOff && (inBooks
        ? <p><a href="#ledger" className="inline-flex min-h-11 items-center font-semibold text-primary-strong">What was really paid: see the ledger entries</a></p>
        : <p>What was really paid is in the books. Finance can look it up.</p>)}
    </>
  );
}

/** Whether it is paid: a payment of it, or, for those who may not see its payments, what the order itself says. */
function Paid({ reference, label, tone, at }: { reference: string | null; label: string; tone?: Tone; at?: string | null }) {
  return <p>Payment{reference && ` ${reference}`}: <Badge tone={tone}>{label}</Badge>{at && ` ${formatWhen(at)}`}</p>;
}

/** The same number can be written in two ways: 0801 111 1111 and +2348011111111. */
const sameNumber = (a: string, b: string | null | undefined) => a.replace(/\D/g, "").slice(-10) === b?.replace(/\D/g, "").slice(-10);

function Call({ who, phone }: { who: string; phone: string }) {
  return (
    <p>
      <a href={`tel:${phone}`} className="inline-flex min-h-11 items-center gap-1 font-semibold text-primary-strong">
        <Phone className="size-4 shrink-0" aria-hidden="true" /> Call {who}: {phone}
      </a>
    </p>
  );
}

function About({ href, children }: { href: string; children: ReactNode }) {
  return <Link href={href} className="inline-flex min-h-11 min-w-0 items-center break-words font-semibold text-primary-strong">About {children}</Link>;
}

/** When things happened, and when they should have. */
function Times({ order: o }: { order: Order }) {
  const over = !!o.delivered_at || CALLED_OFF.includes(o.status) || ["delivered", "completed", "disputed"].includes(o.status);
  const later = o.prep_minutes != null && o.prep_promised_minutes != null && o.prep_minutes !== o.prep_promised_minutes;
  const times: [what: string, at: string | null | undefined, more?: string][] = [
    ["Placed", o.created_at], ["The shop got it", o.submitted_at], ["The shop accepted", o.accepted_at],
    ["Should be ready", o.ready_by, later ? `${o.prep_minutes} minutes, first it was ${o.prep_promised_minutes}` : undefined],
    ["Ready", o.ready_at], ["The rider took it", o.rider_assigned_at], ["The rider was at the pickup", o.arrived_at_shop_at],
    ["Collected", o.picked_up_at], ["The rider was at the door", o.arrived_at_door_at], ["Delivered", o.delivered_at],
    ["Promised for", o.promised_delivery_at], [over ? "The customer expected it" : "The customer expects it", o.told_delivery_at],
    ["We expect it", over ? null : o.estimated_delivery_at],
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
