"use client";

import { formatDateTime, idempotentCalls } from "@gudmeal/api-client";
import { Badge, Button, Card, ErrorState, Price, Skeleton, cn } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { CalendarClock, CircleX, KeyRound, MessageCircleWarning, Printer } from "lucide-react";
import Link from "next/link";
import { use, useState } from "react";
import { CancelOrderButton } from "@/components/cancel-order-button";
import { OrderAgainButton } from "@/components/order-again-button";
import { DeliveryInstructions, NotReceived, ReviewForm } from "@/components/order-forms";
import { LONG_LABEL, OrderHead, OrderHistory, OrderSteps, RiderCard, StaleNote, WaitingCard } from "@/components/order-parts";
import { goToPaymentPage } from "@/components/payment-page";
import { RequireAuth } from "@/components/require-auth";
import { WaybillPanel } from "@/components/waybill-panel";
import { useApi } from "@/lib/api";
import { useAction, useOrderAction } from "@/lib/order-actions";
import { codeHint, isInProgress, isPackage, isWaitingForItsTime, orderTitle } from "@/lib/orders";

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
  const cancel = useOrderAction<"waiting" | "order">(id, () => api.orders.cancel(id, "Cancelled from website"));
  const [keepsWaiting, setKeepsWaiting] = useState<string | null>(null);

  if (order.isLoading) return <div className="container-page py-10"><Skeleton className="h-72" /></div>;
  if (!o) return <div className="container-page py-10"><ErrorState message={order.error?.message ?? "Not found"} onRetry={() => order.refetch()} /></div>;

  const step = o.progress.step;
  const waybill = o.waybill ?? null;
  const can = o.actions ?? {}; // what the server lets the customer do now
  const thing = isPackage(o) ? "booking" : "order";
  const waitsSince = o.waiting ? o.waiting.since ?? "" : null;
  const waiting = waitsSince !== keepsWaiting ? o.waiting : null;
  const code = o.fulfillment === "delivery" ? codes.data?.delivery_code : codes.data?.pickup_code;
  const showCode = waybill ? ["paid", "in_transit"].includes(o.status) : step < 5 && step >= 1;

  return (
    <div className="container-page grid max-w-5xl gap-6 py-8 lg:grid-cols-[1fr_340px] lg:grid-rows-[auto_1fr]">
      <div className="min-w-0 space-y-6">
        {order.error && <StaleNote error={order.error} since={order.dataUpdatedAt} onRetry={() => order.refetch()} />}
        <OrderHead order={o} live={order.error || tracking.error || !enRoute ? undefined : tracking.data} />

        {o.cancellation && (
          <Card className="flex items-start gap-3 p-5 text-sm">
            <CircleX className="size-5 shrink-0 text-danger" aria-hidden="true" />
            <p className="font-semibold">{o.cancellation.text}</p>
          </Card>
        )}

        {waiting && (
          <WaitingCard text={waiting.text}>
            {can.cancel && (
              <div className="grid gap-2 sm:grid-cols-2">
                <Button block className={cn("min-h-11", LONG_LABEL)} onClick={() => setKeepsWaiting(waitsSince)}>Keep waiting</Button>
                <CancelOrderButton shortCode={o.short_code} thing={thing} label="Cancel and refund" onConfirm={() => cancel.mutate("waiting")} pending={cancel.isPending} />
              </div>
            )}
          </WaitingCard>
        )}
        {cancel.error && cancel.variables === "waiting" && <ErrorState message={cancel.error.message} />}

        {can.pay && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-accent bg-accent-soft p-5">
            <p className="text-sm">Payment hasn&apos;t been completed for this {thing} yet.</p>
            <Button className={cn("min-h-11", LONG_LABEL)} onClick={() => pay.mutate()} loading={pay.isPending}>Complete payment</Button>
          </div>
        )}
        {pay.error && <ErrorState message={pay.error.message} />}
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

        {showCode && code && (
          <Card className="flex items-center gap-4 border-primary/40 p-5">
            <KeyRound className="size-6 shrink-0 text-primary" aria-hidden="true" />
            <div className="text-sm">
              <p className="font-semibold">
                {waybill ? (waybill.last_mile === "door" ? "Delivery code" : "Collection code") : o.fulfillment === "delivery" ? "Delivery code" : "Pickup code"}:{" "}
                <span className="font-display text-2xl tracking-[0.3em]">{code}</span>
              </p>
              <p className="text-muted">{codeHint(o)}</p>
            </div>
          </Card>
        )}
        {showCode && !codes.data && codes.error && <ErrorState message={codes.error.message} onRetry={() => codes.refetch()} />}

        <DeliveryInstructions order={o} />
        <ReviewForm order={o} />
      </div>

      <aside className="min-w-0 space-y-4 lg:row-span-2">
        <Card className="space-y-3 p-5">
          <h2 className="font-semibold">{orderTitle(o)}</h2>
          <ul className="space-y-2 text-sm">
            {o.lines.map((ln, i) => (
              <li key={i} className="flex justify-between gap-2">
                <span>{ln.quantity} × {ln.name}{ln.selection_labels.length > 0 && <span className="block text-xs text-muted">{ln.selection_labels.join(" · ")}</span>}</span>
                <Price kobo={ln.line_total_kobo} />
              </li>
            ))}
          </ul>
          <div className="flex justify-between border-t border-border pt-2 font-bold"><span>Total</span><Price kobo={o.breakdown.total_kobo} /></div>
          {o.refund_total_kobo > 0 && <Badge tone="warning">Refunded <Price kobo={o.refund_total_kobo} /></Badge>}
          {o.delivery_address && <p className="text-xs text-muted">Delivering to {[o.delivery_address.line1, o.delivery_address.area].filter(Boolean).join(", ")}</p>}
        </Card>
        {can.reorder && <OrderAgainButton orderId={o.id} />}
        {can.cancel && !waiting && (
          <CancelOrderButton shortCode={o.short_code} thing={thing} onConfirm={() => cancel.mutate("order")} pending={cancel.isPending} />
        )}
        {o.cancel_note && !(can.cancel && waiting) && <p className="text-center text-sm text-muted">{o.cancel_note}</p>}
        {cancel.error && cancel.variables === "order" && <ErrorState message={cancel.error.message} />}
        {["paid", "partially_refunded", "refunded"].includes(o.payment.status) && (
          <Link href={`/orders/${o.id}/receipt`} className={LINK}><Printer className="size-4 shrink-0" aria-hidden="true" /> Print my receipt</Link>
        )}
        {can.report_problem && (
          <Link href={`/support?order=${o.id}`} className={LINK}><MessageCircleWarning className="size-4 shrink-0" aria-hidden="true" /> Report a problem</Link>
        )}
        <NotReceived order={o} />
        {!can.report_problem && (
          <Link href={`/support?order=${o.id}`} className="flex min-h-11 items-center justify-center text-sm text-muted underline-offset-2 hover:underline">
            Need help with this {thing}?
          </Link>
        )}
      </aside>

      {!waybill && <div className="min-w-0"><OrderHistory order={o} /></div>}
    </div>
  );
}
