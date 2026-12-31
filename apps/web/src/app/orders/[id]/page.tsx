"use client";

import { formatDateTime, idempotentCalls } from "@gudmeal/api-client";
import { Button, Card, ErrorState, Price, Skeleton, cn } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { CalendarClock, CircleX, MessageCircleWarning, Printer } from "lucide-react";
import Link from "next/link";
import { use, useState } from "react";
import { Breakdown } from "@/components/breakdown";
import { CancelOrderButton } from "@/components/cancel-order-button";
import { OrderAgainButton } from "@/components/order-again-button";
import { DeliveryInstructions, NotReceived, ReviewForm } from "@/components/order-forms";
import {
  CollectAt, DeliveryPhoto, HandoverCode, LONG_LABEL, NoOrder, OrderHead, OrderHistory, OrderRequest, OrderSteps, RiderCard, StaleNote,
  WaitingCard,
} from "@/components/order-parts";
import { isSoldOut, PayProblem } from "@/components/pay-problem";
import { goToPaymentPage } from "@/components/payment-page";
import { RefundCards } from "@/components/refund-cards";
import { RequireAuth } from "@/components/require-auth";
import { SoldOutChoice, SoldOutLines, SoldOutQuestions } from "@/components/sold-out";
import { WaybillPanel } from "@/components/waybill-panel";
import { addressLine } from "@/lib/address";
import { useApi } from "@/lib/api";
import { useSeen } from "@/lib/notices";
import { useAction, useOrderAction } from "@/lib/order-actions";
import { isCollected, isInProgress, isPackage, isWaitingForItsTime, moneyBack, orderTitle } from "@/lib/orders";

const DELIVERED = ["delivered", "completed", "partially_refunded"];
const LINK = "flex min-h-11 items-center justify-center gap-2 rounded-full border border-border bg-surface px-4 py-2 text-center text-sm font-semibold hover:bg-surface-muted";

export default function OrderPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return <RequireAuth><OrderDetail key={id} id={id} /></RequireAuth>;
}

function OrderDetail({ id }: { id: string }) {
  const api = useApi();
  // Polls the API while the order is live; production can switch to a Firestore listener on orders/{id}. It also asks while
  // the browser says that it is offline ("always"), so that the page can say what is wrong instead of standing still.
  const order = useQuery({
    queryKey: ["order", id], queryFn: () => api.orders.get(id), networkMode: "always", refetchOnReconnect: true,
    refetchInterval: (q) => (q.state.data && isInProgress(q.state.data) ? 5000 : false),
  });
  const o = order.data;
  useSeen((n) => n.data.order_id === id, o?.updated_at);
  const enRoute = Boolean(o && !o.waybill && ["rider_assigned", "picked_up", "in_transit"].includes(o.status));
  const codes = useQuery({
    queryKey: ["codes", id], queryFn: () => api.orders.codes(id), networkMode: "always", refetchOnReconnect: true,
    enabled: o?.payment.status === "paid",
  });
  const tracking = useQuery({
    queryKey: ["tracking", id], queryFn: () => api.orders.tracking(id), networkMode: "always", enabled: enRoute, refetchInterval: 5000,
  });
  // The key is kept only until the API answers: trying again after a refusal is a new request (see `idempotentCalls`).
  const [sendPay] = useState(() => idempotentCalls("checkout"));
  const pay = useAction({
    mutationFn: () => sendPay({ order: id }, (key) => api.orders.checkout(id, key)),
    onSuccess: goToPaymentPage,
    onSettled: () => { void order.refetch(); },
  });
  // Where it was pressed: a refusal is shown there, also when the order has moved on and the button is gone.
  const cancel = useOrderAction<{ from: "waiting" | "order"; reason?: string }>(id, ({ reason }) => api.orders.cancel(id, reason));
  const [keepsWaiting, setKeepsWaiting] = useState<string | null>(null);

  if (order.isLoading) return <div className="container-page py-10"><Skeleton className="h-72" /></div>;
  if (!o) return <div className="container-page py-10"><NoOrder error={order.error} onRetry={() => order.refetch()} /></div>;

  const step = o.progress.step;
  const waybill = o.waybill ?? null;
  const can = o.actions ?? {}; // what the server lets the customer do now
  const thing = isPackage(o) ? "booking" : "order";
  const money = moneyBack(o);
  const waitsSince = o.waiting ? o.waiting.since ?? "" : null;
  const waiting = waitsSince !== keepsWaiting ? o.waiting : null;
  // What is sold out since the order was placed. (When the shop takes no orders at all, the server names nothing.)
  const soldOut = pay.error && isSoldOut(pay.error) ? (pay.error.details.items as string[] | undefined) ?? [] : [];
  const code = o.fulfillment === "delivery" ? codes.data?.delivery_code : codes.data?.pickup_code;
  const showCode = waybill ? ["paid", "in_transit"].includes(o.status) : step < 5 && step >= 1;
  const toCollect = isCollected(o) && step >= 0 && step < 5;
  const paid = step !== 0 || o.payment.status === "paid"; // a paid waybill is at step 0 until it is at the hub
  const refunds = o.status === "refund_pending" || o.refund_total_kobo > 0 || Boolean(o.changes?.some((c) => c.refund_kobo > 0));

  return (
    <div className="container-page grid max-w-5xl gap-6 py-8 lg:grid-cols-[1fr_340px] lg:grid-rows-[auto_1fr]">
      <div className="min-w-0 space-y-6">
        <SoldOutQuestions order={o} />
        {order.error && <StaleNote error={order.error} since={order.dataUpdatedAt} onRetry={() => order.refetch()} />}
        <OrderHead order={o} live={order.error || tracking.error || !enRoute ? undefined : tracking.data} />

        {o.cancellation && (
          <Card className="flex items-start gap-3 p-5 text-sm">
            <CircleX className="size-5 shrink-0 text-danger" aria-hidden="true" />
            <p className="font-semibold">{o.cancellation.text}</p>
          </Card>
        )}
        {paid && <RefundCards orderId={o.id} expected={refunds} late={o.status === "cancelled" && o.payment.status !== "paid"} news={o} />}
        <OrderRequest order={o} />

        {waiting && (
          <WaitingCard text={waiting.text}>
            {can.cancel && (
              <div className="grid gap-2 sm:grid-cols-2">
                <Button block className={cn("min-h-11", LONG_LABEL)} onClick={() => setKeepsWaiting(waitsSince)}>Keep waiting</Button>
                <CancelOrderButton shortCode={o.short_code} thing={thing} money={money} label="Cancel and refund" pending={cancel.isPending}
                  onConfirm={(reason) => cancel.mutate({ from: "waiting", reason })} />
              </div>
            )}
          </WaitingCard>
        )}
        {cancel.error && cancel.variables.from === "waiting" && <ErrorState message={cancel.error.message} />}

        {can.pay && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-accent bg-accent-soft p-5">
            <p className="text-sm">Payment hasn&apos;t been completed for this {thing} yet.</p>
            <Button className={cn("min-h-11", LONG_LABEL)} onClick={() => pay.mutate()} loading={pay.isPending}>Complete payment</Button>
          </div>
        )}
        {pay.error && (
          <div className="space-y-3">
            <PayProblem error={pay.error} />
            {/* The cart it came from is empty by now. */}
            {can.pay && soldOut.length > 0 && <OrderAgainButton order={o} />}
          </div>
        )}
        {can.pay === false && step === 0 && o.group_order_id && (
          <Card className="p-5 text-sm">
            <p className="font-semibold">Waiting for everyone to pay their share</p>
            <p className="text-muted">Your order goes ahead when every share is paid.</p>
            <Link href={`/group/${o.group_order_id}`} className="inline-flex min-h-11 items-center font-bold text-primary underline">Open the group order</Link>
          </Card>
        )}

        {waybill ? <WaybillPanel order={o} /> : step >= 0 && <OrderSteps order={o} />}

        {isWaitingForItsTime(o) && (
          <Card className="flex items-center gap-4 p-5">
            <CalendarClock className="size-6 shrink-0 text-primary" aria-hidden="true" />
            <div className="text-sm">
              <p className="font-semibold">Scheduled for {formatDateTime(o.scheduled_for)}</p>
              <p className="text-muted">Paid. {o.restaurant_name} gets it in time for that.</p>
            </div>
          </Card>
        )}

        {enRoute && <RiderCard order={o} tracking={tracking.data} />}

        {(toCollect || (showCode && code)) && (
          <Card className="space-y-4 border-primary/40 p-5">
            {toCollect && <CollectAt order={o} />}
            {showCode && code && <HandoverCode order={o} code={code} />}
          </Card>
        )}
        {showCode && !codes.data && codes.error && <ErrorState message={codes.error.message} onRetry={() => codes.refetch()} />}
        <DeliveryPhoto order={o} />

        <DeliveryInstructions order={o} />
        <ReviewForm order={o} />
      </div>

      <aside className="min-w-0 space-y-4 lg:row-span-2">
        <Card className="space-y-3 p-5">
          <h2 className="font-semibold">{orderTitle(o)}</h2>
          <ul className="space-y-2 text-sm">
            {o.lines.map((ln, i) => (
              <li key={i} className="flex justify-between gap-2">
                <span className="min-w-0 break-words">
                  {ln.quantity} × {ln.name}
                  {ln.selection_labels.length > 0 && <span className="block text-xs text-muted">{ln.selection_labels.join(" · ")}</span>}
                  {ln.notes && <span className="block text-xs italic text-muted">“{ln.notes}”</span>}
                </span>
                <Price kobo={ln.line_total_kobo} />
              </li>
            ))}
          </ul>
          <SoldOutLines order={o} />
          <SoldOutChoice order={o} />
          {!isPackage(o) && <div className="border-t border-border pt-3"><Breakdown orders={[o]} compact /></div>}
          <div className="flex justify-between border-t border-border pt-2 font-bold"><span>Total</span><Price kobo={o.breakdown.total_kobo} /></div>
          {o.refund_total_kobo > 0 && (
            <div className="flex justify-between text-sm font-semibold"><span>Refunded</span><Price kobo={o.refund_total_kobo} /></div>
          )}
          {o.delivery_address && (
            <p className="break-words text-xs text-muted">
              {step < 0 ? "Address:" : DELIVERED.includes(o.status) ? "Delivered to" : "Delivering to"} {addressLine(o.delivery_address)}
            </p>
          )}
        </Card>
        {can.reorder && <OrderAgainButton order={o} />}
        {can.cancel && !waiting && (
          <CancelOrderButton shortCode={o.short_code} thing={thing} money={money} pending={cancel.isPending}
            onConfirm={(reason) => cancel.mutate({ from: "order", reason })} />
        )}
        {o.cancel_note && !(can.cancel && waiting) && <p className="text-center text-sm text-muted">{o.cancel_note}</p>}
        {cancel.error && cancel.variables.from === "order" && <ErrorState message={cancel.error.message} />}
        {["paid", "partially_refunded", "refunded"].includes(o.payment.status) && (
          <Link href={`/orders/${o.id}/receipt`} className={LINK}><Printer className="size-4 shrink-0" aria-hidden="true" /> Print my receipt</Link>
        )}
        {can.report_problem && (
          <Link href={`/support/new?order=${o.id}`} className={LINK}><MessageCircleWarning className="size-4 shrink-0" aria-hidden="true" /> Report a problem</Link>
        )}
        <NotReceived order={o} />
        {!can.report_problem && (
          <Link href={`/support/new?order=${o.id}`} className="flex min-h-11 items-center justify-center text-sm text-muted underline-offset-2 hover:underline">
            Need help with this {thing}?
          </Link>
        )}
      </aside>

      <div className="min-w-0"><OrderHistory order={o} /></div>
    </div>
  );
}
