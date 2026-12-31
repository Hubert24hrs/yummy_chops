"use client";

import {
  ApiError, formatTime, formatWhen, idempotentCalls, type Order, type OrderChange, type OrderStatus, type PricedLine, type SoldOutReport,
} from "@gudmeal/api-client";
import { Badge, Button, Card, Input, Price, StatusBadge, cn } from "@gudmeal/ui";
import { useIsMutating, useMutation, useQueryClient } from "@tanstack/react-query";
import { Bike, CalendarClock, Check, CircleCheck, Clock, Phone, Store, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { useApi } from "@/lib/api";
import { countdown, useNow } from "@/lib/now";
import { useMyShops } from "@/lib/shops";
import { CallOffDialog, MoreTimeDialog, NotTickedDialog } from "./order-dialogs";
import { SoldOutDialog, SoldOutThings, freeLines } from "./sold-out";

const HURRY_SECONDS = 120;
/** Money went back to the customer, or our team still looks into the order. The order's own figure does not know what that
 * costs the shop (the payouts and the insights do), so the card promises nothing. */
const NOT_SETTLED: OrderStatus[] = ["refund_pending", "partially_refunded", "refunded", "disputed"];
export const earningOf = ({ cancellation, status, restaurant_earning_kobo }: Order) =>
  (cancellation || NOT_SETTLED.includes(status) ? undefined : restaurant_earning_kobo);

/** The customer gets everything back, and the shop earns nothing on it. A shop that had it ready when somebody else called it
 * off is paid all the same (`_paid_all_the_same` in the server's domain/refunds.py), and so may be one whose order our team or
 * its rider ended: a notice tells it, and the card does not say that the money goes back. */
const earnsNothing = ({ status, cancellation, accepted_at, ready_at }: Order) => ["refund_pending", "refunded", "cancelled"].includes(status)
  && (!accepted_at || cancellation?.by === "shop" || (!ready_at && ["customer", "system"].includes(cancellation?.by ?? "")));

/** `asOf`: when the server sent this order (its seconds count down from then). `ticked`: the lines packed so far. `wanted`:
 * somebody came to the board for this one. */
export function OrderCard({ order, rid, asOf, ticked, onTick, wanted }: {
  order: Order; rid: string; asOf: number; ticked: number[]; onTick: (line: number, done: boolean) => void; wanted?: boolean;
}) {
  const api = useApi();
  const qc = useQueryClient();
  const usual = useMyShops().data?.find((m) => m.restaurant.id === rid)?.restaurant.avg_prep_minutes;
  const [typedPrep, setTypedPrep] = useState<string | null>(null);
  const prep = typedPrep ?? String(order.prep_minutes ?? usual ?? 20);
  const [code, setCode] = useState("");
  const [asking, setAsking] = useState<"call off" | "more time" | "not ticked" | "sold out" | null>(null);
  /** A report that got no answer keeps its number when it is sent again, so that it counts once. When the order shows that it
   * did arrive, the same words are another report. */
  const [onceEach] = useState(() => idempotentCalls("sold-out"));
  // One step at a time: a second press does nothing, and the buttons stay busy until the list shows the result (also when
  // the card moved to another column). Without a connection it fails at once, instead of being sent by itself later on.
  const mutationKey = ["order-step", order.id];
  const step = useMutation({
    mutationKey,
    networkMode: "always",
    mutationFn: (send: () => Promise<unknown>) => send(),
    onSuccess: () => {
      setAsking(null);
      return qc.invalidateQueries({ queryKey: ["orders", rid] });
    },
    onError: (e) => {
      if (!(e instanceof ApiError) || e.status !== 409) return;
      // The order, or what there is of something, is not what this page shows any more.
      void qc.invalidateQueries({ queryKey: ["orders", rid] });
      void qc.invalidateQueries({ queryKey: ["menu", rid] });
    },
  });
  const busy = useIsMutating({ mutationKey }) > 0;
  const run = (send: () => Promise<unknown>) => { if (!qc.isMutating({ mutationKey })) step.mutate(send); };
  const ask = (what: typeof asking) => {
    if (!busy) step.reset(); // the last error was about something else
    setAsking(what);
  };
  const error = step.error ? step.error.message : null;
  const problem = error && !asking && <p id={`problem-${order.id}`} role="alert" className="text-sm font-semibold text-danger">{error}</p>;

  const can = order.actions ?? {};
  /** Also while the customer chooses what to do about something that is sold out: then it can't be marked ready. */
  const packing = can.ready || can.change_items;
  const split = order.payment.split_to_business_kobo ?? 0;
  const earning = earningOf(order);
  const minutes = Number(prep);
  const minutesFit = Number.isInteger(minutes) && minutes >= 1 && minutes <= 180;
  const allTicked = order.lines.every((_, i) => ticked.includes(i));
  const ready = () => run(() => api.partner.ready(rid, order.id, ticked));
  const callOff = (reason: string, soldOut: string[]) => run(async () => {
    await api.partner.reject(rid, order.id, reason, soldOut);
    if (soldOut.length) void qc.invalidateQueries({ queryKey: ["menu", rid] }); // they are switched off now
  });
  const reportSoldOut = (report: Omit<SoldOutReport, "id">) => run(async () => {
    await onceEach({ report, before: order.changes?.length }, (id) => api.partner.reportSoldOut(rid, order.id, { ...report, id }));
    if (report.sold_out) void qc.invalidateQueries({ queryKey: ["menu", rid] });
  });
  const found = (change: OrderChange) => run(async () => {
    await api.partner.withdrawSoldOut(rid, order.id, change.id);
    void qc.invalidateQueries({ queryKey: ["menu", rid] }); // it is back on it, when the report had taken it off
  });
  const dialog = { order, busy, error, onClose: () => ask(null) };

  return (
    <Card id={cardId(order.id)} tabIndex={-1} className={cn("space-y-3 p-4", wanted && "ring-2 ring-primary")}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-min flex-1">
          <p className="whitespace-nowrap font-display text-lg">#{order.short_code}</p>
          <p className="wrap-anywhere text-xs text-muted">{formatWhen(order.created_at)} · {order.customer_name ?? "Customer"}</p>
        </div>
        <div className="flex flex-col items-end gap-1">
          <StatusBadge status={order.status} />
          <Badge tone={order.fulfillment === "pickup" ? "warning" : "info"}>
            {order.fulfillment === "pickup" ? <><Store className="size-3" aria-hidden="true" /> Pickup</> : <><Bike className="size-3" aria-hidden="true" /> Delivery</>}
          </Badge>
        </div>
      </div>
      {order.scheduled_for && (
        <Badge tone="warning"><CalendarClock className="size-3 shrink-0" aria-hidden="true" /> {`For ${formatWhen(order.scheduled_for)}`}</Badge>
      )}
      {can.accept && order.accept_seconds_left != null && <AnswerTime seconds={order.accept_seconds_left} asOf={asOf} />}
      {order.ready_at ? <p className="flex items-center gap-2 text-sm"><CircleCheck className="size-4 shrink-0" aria-hidden="true" /> Marked ready at {formatTime(order.ready_at)}</p>
        : packing && order.ready_by && <ReadyBy by={order.ready_by} late={!!order.late} />}
      {!!order.allergy_notes?.length && (
        <div className="flex gap-2 rounded-md border-2 border-danger p-3 text-danger">
          <TriangleAlert className="size-6 shrink-0" aria-hidden="true" />
          <p className="min-w-0 break-words"><strong className="block">Allergy: {order.allergy_notes.join(" · ")}</strong> <span className="text-sm">Keep it out of this order.</span></p>
        </div>
      )}
      <ul className="space-y-1 text-sm">
        {order.lines.map((line, i) => (
          <li key={i}>
            {packing ? (
              <label className="flex min-h-11 cursor-pointer items-start gap-3 rounded-md py-2">
                <input type="checkbox" className="size-5 shrink-0 accent-primary" checked={ticked.includes(i)} onChange={(e) => onTick(i, e.target.checked)} />
                <LineText line={line} />
              </label>
            ) : (
              <span className="flex gap-2">
                {order.checked_lines?.includes(i) && <Check className="size-5 shrink-0 text-success" role="img" aria-label="Checked" />}
                <LineText line={line} />
              </span>
            )}
          </li>
        ))}
      </ul>
      <SoldOutThings order={order} busy={busy} onFound={found} />
      {order.cancellation ? (
        <div className="space-y-1 text-sm">
          <p className="font-semibold">{order.cancellation.text}</p>
          {split > 0 && earnsNothing(order) && (
            <p>Paystack sends <Price kobo={split} /> for this order to your bank account. The customer gets their money back, so we take it off what you earn next.</p>
          )}
        </div>
      ) : earning !== undefined && (
        <div className="space-y-1 text-xs">
          <Badge tone="success"><CircleCheck className="size-3" aria-hidden="true" /> Payment received</Badge>
          <Earning kobo={earning} split={split} />
        </div>
      )}
      <RiderInfo order={order} />
      {order.pickup_code && (
        <div className="rounded-md border-2 border-secondary p-3 text-center">
          <p className="text-sm font-semibold">Read this code to the rider</p>
          <p className="font-display text-3xl tabular-nums tracking-widest">{order.pickup_code}</p>
        </div>
      )}
      {!can.handover && problem}

      {can.accept && (
        <label className="flex flex-wrap items-center gap-2 text-sm">Prep time
          <span className="flex items-center gap-2">
            <span className="w-20">
              <Input type="number" inputMode="numeric" min={1} max={180} value={prep} onChange={(e) => setTypedPrep(e.target.value)} aria-invalid={!minutesFit} />
            </span> min
          </span>
          {!minutesFit && <span className="text-danger">(1 to 180)</span>}
        </label>
      )}
      <div className="grid grid-cols-1 gap-2 empty:hidden">
        {can.accept && (
          <Button className="min-h-11" onClick={() => run(() => api.partner.accept(rid, order.id, minutes))} loading={busy} disabled={!minutesFit}>Confirm order</Button>
        )}
        {can.reject && <Button variant="outline" className="min-h-11" disabled={busy} onClick={() => ask("call off")}>Reject</Button>}
        {can.preparing && (
          <Button variant="secondary" className="min-h-11" onClick={() => run(() => api.partner.preparing(rid, order.id))} loading={busy}>Start preparing</Button>
        )}
        {can.ready && (
          <Button variant={can.preparing ? "outline" : "secondary"} className="min-h-11" loading={busy && !can.preparing} disabled={busy}
            onClick={() => (allTicked ? ready() : ask("not ticked"))}>Mark ready</Button>
        )}
        {can.more_time && <Button variant="outline" className="min-h-11" disabled={busy} onClick={() => ask("more time")}>Need more time</Button>}
        {can.change_items && freeLines(order).length > 0 && (
          <Button variant="outline" className="min-h-11" disabled={busy} onClick={() => ask("sold out")}>
            <span className="whitespace-normal">Something is sold out</span>
          </Button>
        )}
        {can.cannot_fulfil && (
          <Button variant="ghost" className="min-h-11" disabled={busy} onClick={() => ask("call off")}>
            <span className="whitespace-normal">Can&apos;t fulfil this order</span>
          </Button>
        )}
      </div>
      {can.handover && (
        <form className="grid gap-2" onSubmit={(e) => { e.preventDefault(); run(() => api.partner.handover(rid, order.id, code)); }}>
          <label htmlFor={`code-${order.id}`} className="sr-only">Customer pickup code</label>
          <Input id={`code-${order.id}`} value={code} onChange={(e) => setCode(e.target.value)} inputMode="numeric" autoComplete="off" maxLength={4} placeholder="Pickup code"
            aria-describedby={problem ? `problem-${order.id}` : undefined} />
          {problem /* about the code: the server says which one it is not, and whom to ask */}
          <Button type="submit" className="min-h-11" loading={busy} disabled={code.length !== 4}>Hand over</Button>
        </form>
      )}
      {asking === "call off" && <CallOffDialog {...dialog} onCallOff={callOff} />}
      {asking === "more time" && <MoreTimeDialog {...dialog} onAdd={(more, readyBy) => run(() => api.partner.moreTime(rid, order.id, more, readyBy))} />}
      {asking === "not ticked" && <NotTickedDialog {...dialog} ticked={ticked} onReady={ready} />}
      {asking === "sold out" && <SoldOutDialog {...dialog} rid={rid} error={step.error} onReport={reportSoldOut} />}
    </Card>
  );
}

/** Where a card is on the page, for what opens the board at one order. */
export const cardId = (orderId: string) => `order-${orderId}`;

/** `split`: what Paystack sends to the shop's bank account, as it was when the customer paid. Something may have come off the
 * order since then. */
function Earning({ kobo, split }: { kobo: number; split: number }) {
  return (
    <p className="text-muted">
      Your earning: <Price kobo={kobo} className="font-semibold text-text" />
      {split > kobo
        ? <>. Paystack sends <Price kobo={split} /> to your bank account, and we take the <Price kobo={split - kobo} /> too much off what you earn next.</>
        : split > 0 ? " · Paystack sends it to your bank account" : " · in your weekly payout"}
    </p>
  );
}

function LineText({ line }: { line: PricedLine }) {
  return (
    <span className="min-w-0 break-words">
      <strong>{line.quantity}×</strong> {line.name}
      {line.selection_labels.length > 0 && <span className="block">{line.selection_labels.join(" · ")}</span>}
      {line.notes && <span className="block font-semibold text-primary-strong">“{line.notes}”</span>}
    </span>
  );
}

/** How long the shop still has to answer: the server's seconds, counted down here. A computer whose clock is wrong shows
 * the right time too. */
function AnswerTime({ seconds, asOf }: { seconds: number; asOf: number }) {
  const left = Math.max(0, Math.ceil(seconds - Math.max(0, useNow() - asOf) / 1000));
  return (
    <p role="timer" className={cn("flex items-center gap-2 rounded-md px-3 py-2 text-sm font-semibold",
      left < HURRY_SECONDS ? "bg-danger text-on-primary" : "bg-accent-soft")}>
      <Clock className="size-4 shrink-0" aria-hidden="true" />
      {left > 0 ? `${countdown(left)} left to answer` : "Time is up. Answer now, before the order is cancelled."}
    </p>
  );
}

/** When the shop said it would be ready. The server decides whether that is late; the minutes come from this computer's
 * clock, and are left out when it does not agree with the server. */
function ReadyBy({ by, late }: { by: string; late: boolean }) {
  const minutes = (Date.parse(by) - useNow()) / 60_000;
  const count = late && minutes < 0 ? `${Math.ceil(-minutes)} min late` : !late && minutes > 0 ? `${Math.ceil(minutes)} min left` : "";
  return (
    <p className={cn("flex items-start gap-2 text-sm", late && "font-semibold text-danger")}>
      <Clock className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
      <span>
        Ready by {formatTime(by)}{count && ` · ${count}`}{" "}
        {late && <Badge tone="danger"><TriangleAlert className="size-3" aria-hidden="true" /> Late</Badge>}
      </span>
    </p>
  );
}

/** The rider coming for the order (name, number, about how many minutes away, or that they are here), or the one who has it. */
function RiderInfo({ order }: { order: Order }) {
  const coming = order.status === "rider_assigned";
  const here = coming && order.arrived_at_shop_at;
  const rider = order.rider;
  if (!rider && !order.rider_name) return null;
  return (
    <div className="space-y-1 rounded-md border border-border p-2 text-sm">
      {here && (
        <p className="flex items-center gap-2 rounded-md bg-accent-soft p-2 font-semibold">
          <Bike className="size-5 shrink-0" aria-hidden="true" /> Rider is here, since {formatTime(order.arrived_at_shop_at)}
        </p>
      )}
      {rider ? (
        <>
          <p className="flex flex-wrap items-center gap-1">
            <Bike className="size-4 shrink-0" aria-hidden="true" /> {here ? "Rider:" : coming ? "Rider on the way:" : "Picked up by"} <strong className="min-w-0 break-words">{rider.name}</strong>
            {rider.verified && <Badge tone="success">Verified</Badge>}
          </p>
          {rider.phone && (
            <a href={`tel:${rider.phone}`} className="flex min-h-11 items-center gap-1 font-semibold text-primary-strong">
              <Phone className="size-4 shrink-0" aria-hidden="true" /> {rider.phone}
            </a>
          )}
          {coming && !here && rider.eta_minutes != null && <p>Arrives in about {rider.eta_minutes} min</p>}
        </>
      ) : <p>Rider: <strong>{order.rider_name}</strong></p>}
    </div>
  );
}
