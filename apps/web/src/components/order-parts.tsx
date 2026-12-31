"use client";

import {
  ApiError, directionsUrl, formatDateTime, formatTime, formatWhen, isMeasured, type Order, type OrderEvent, type Tracking,
} from "@gudmeal/api-client";
import { Badge, Button, Card, ErrorState, MapView, Skeleton, cn, type MapPin } from "@gudmeal/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Bike, Camera, Check, CloudOff, Headset, Hourglass, KeyRound, Navigation, Phone, Store } from "lucide-react";
import Link from "next/link";
import { useEffect, useState, type ReactNode } from "react";
import { PrivatePhoto } from "@/components/private-photo";
import { useApi } from "@/lib/api";
import { GOOGLE_MAPS_BROWSER_KEY } from "@/lib/maps";
import {
  arrival, codeHint, isInProgress, isPackage, orderSteps, pickupTime, reachedStep, riderName, riderNews, wantedTime, type Timed,
} from "@/lib/orders";

/** For buttons whose label may need two lines with large letters on a narrow phone; by itself a button has one line. */
export const LONG_LABEL = "h-auto! whitespace-normal! py-2";

/** Why the server refused what was pressed, in its words, next to the button. */
export function Problem({ error }: { error: Error | null }) {
  return error && <p role="alert" className="text-sm text-danger">{error.message}</p>;
}

/**
 * An order that did not come. The server says 404 for one that is not there and for one of another account: trying again
 * brings the same, so this leads on. For everything else there is "Try again".
 */
export function NoOrder({ error, onRetry }: { error: Error | null; onRetry: () => void }) {
  if (!(error instanceof ApiError && error.status === 404)) return <ErrorState message={error?.message ?? "Order not found"} onRetry={onRetry} />;
  const link = "inline-flex min-h-11 items-center rounded-full border border-border bg-surface px-5 py-2 text-sm font-semibold hover:bg-surface-muted";
  return (
    <div className="space-y-4">
      <ErrorState title="We can't find this order" message="It may have been placed with another account. You can switch accounts under Profile." />
      <div className="flex flex-wrap gap-2">
        <Link href="/orders" className={link}>Orders</Link>
        <Link href="/account" className={link}>Profile</Link>
      </div>
    </div>
  );
}

/** The last refresh failed: the page keeps what it knew, and says what is wrong and from when that is. */
export function StaleNote({ error, since, onRetry }: { error: Error; since: number; onRetry: () => Promise<unknown> }) {
  const [trying, setTrying] = useState(false);
  return (
    <div role="status" className="flex flex-wrap items-center gap-3 rounded-lg border border-accent bg-accent-soft p-4 text-sm">
      <CloudOff className="size-5 shrink-0 text-warning" aria-hidden="true" />
      <p className="min-w-0 flex-1 basis-48">
        <strong className="block">{error.message}</strong>
        <span>What you see here is from {formatWhen(new Date(since).toISOString())}.</span>
      </p>
      <Button variant="outline" className="min-h-11" loading={trying}
        onClick={() => { setTrying(true); void onRetry().finally(() => setTrying(false)); }}>Try again</Button>
    </div>
  );
}

/** "Arrives about 2:20 PM", and what was promised before when it comes later. */
export function ArrivalTime({ order }: { order: Timed }) {
  const eta = arrival(order);
  if (!eta) return null;
  return <>{eta.words} <strong className="whitespace-nowrap">{eta.at}</strong>{eta.was && <> <span className="whitespace-nowrap text-sm text-muted">was {eta.was}</span></>}</>;
}

/** What is happening, in the server's words, and when it arrives. `live`: the rider's position, only while it is fresh. */
export function OrderHead({ order: o, live }: { order: Order; live?: Tracking }) {
  const eta = arrival(o);
  const pickup = pickupTime(o);
  const wanted = wantedTime(o);
  return (
    <div>
      <p className="text-sm text-muted">{isPackage(o) ? "Booking" : "Order"} #{o.short_code} · {formatDateTime(o.created_at)}</p>
      <h1 className="font-display text-3xl" aria-live="polite">{o.progress.label}</h1>
      {pickup ? <p className="mt-1 text-lg">Pickup: <strong>{pickup}</strong></p> : wanted && <p className="mt-1 text-lg">For <strong>{wanted}</strong></p>}
      {eta && <p className="mt-1 text-lg"><ArrivalTime order={o} /></p>}
      {eta && !!live?.eta_minutes && (
        <p className="text-sm text-muted">In about {live.eta_minutes} min {isMeasured(live.eta_source) ? "(live traffic)" : "(estimate)"}</p>
      )}
    </div>
  );
}

/**
 * The timeline: what is done, the last thing that has happened, and in pale what is still to come. Its steps share the width;
 * with large letters on a narrow phone they go on in a second row.
 */
export function OrderSteps({ order: o }: { order: Order }) {
  const at = reachedStep(o);
  return (
    <Card className="p-5">
      <ol className="flex flex-wrap gap-x-2 gap-y-3" aria-label="Order progress">
        {orderSteps(o).map((label, i) => (
          <li key={label} aria-current={i === at ? "step" : undefined} className="min-w-min flex-1 basis-0 space-y-1.5">
            <div className="flex h-3 items-center gap-1">
              <span className={cn("h-1.5 flex-1 rounded-full", i < at ? "bg-secondary" : i === at ? "bg-primary" : "bg-border")} />
              {i < at && <Check className="size-3 shrink-0 text-secondary" role="img" aria-label="Done" />}
            </div>
            <p className={cn("text-[11px] sm:text-xs", i <= at ? "font-semibold" : "text-muted")}>{label}</p>
          </li>
        ))}
      </ol>
    </Card>
  );
}

/** No rider has taken it for longer than usual: the server's words, and the customer decides (`children`: the buttons). */
export function WaitingCard({ text, children }: { text: string; children?: ReactNode }) {
  return (
    <div role="status" className="space-y-4 rounded-lg border border-accent bg-accent-soft p-5">
      <p className="flex items-start gap-3 text-sm">
        <Hourglass className="mt-0.5 size-5 shrink-0 text-warning" aria-hidden="true" />
        <span className="font-semibold">{text}</span>
      </p>
      {children}
    </div>
  );
}

const VEHICLES: Record<string, string> = { bicycle: "Bicycle", motorcycle: "Motorcycle", car: "Car" };

/** The rider who has the order: where they are, what they ride, and how to reach them while the number is there. */
export function RiderCard({ order: o, tracking }: { order: Order; tracking?: Tracking }) {
  const phone = o.rider?.phone;
  const details = [
    VEHICLES[o.rider?.vehicle ?? ""], phone, tracking?.updated_at && `updated ${formatTime(tracking.updated_at)}`,
  ].filter(Boolean);
  return (
    <Card className="space-y-4 p-5">
      {tracking && <MapView height={260} route={tracking.route_polyline} googleKey={GOOGLE_MAPS_BROWSER_KEY} pins={livePins(o, tracking)} />}
      <div className="flex flex-wrap items-center gap-4">
        <span className="grid size-12 shrink-0 place-items-center rounded-full bg-secondary-soft text-secondary"><Bike className="size-6" aria-hidden="true" /></span>
        <div className="min-w-0 flex-1 basis-48 text-sm">
          <p className="font-semibold">{riderNews(o)}</p>
          {details.length > 0 && <p className="text-muted">{details.join(" · ")}</p>}
        </div>
        {phone && (
          <a href={`tel:${phone}`}
            className="inline-flex min-h-11 w-full items-center justify-center gap-2 rounded-full bg-secondary px-5 py-2 text-center text-sm font-semibold text-on-secondary hover:opacity-90 sm:w-auto">
            <Phone className="size-4 shrink-0" aria-hidden="true" /> Call {riderName(o)}
          </a>
        )}
      </div>
    </Card>
  );
}

/** The code that the order is handed over with, and who needs it. */
export function HandoverCode({ order: o, code }: { order: Order; code: string }) {
  const name = o.waybill ? (o.waybill.last_mile === "door" ? "Delivery code" : "Collection code") : o.fulfillment === "delivery" ? "Delivery code" : "Pickup code";
  return (
    <div className="flex items-center gap-4">
      <KeyRound className="size-6 shrink-0 text-primary" aria-hidden="true" />
      <div className="min-w-0 text-sm">
        <p className="font-semibold">{name}: <span className="font-display text-2xl tracking-[0.3em]">{code}</span></p>
        <p className="text-muted">{codeHint(o)}</p>
      </div>
    </div>
  );
}

/** Where an order that the customer collects themselves is, and the way there. */
export function CollectAt({ order: o }: { order: Order }) {
  return (
    <div className="flex items-start gap-4 text-sm">
      <Store className="mt-0.5 size-6 shrink-0 text-primary" aria-hidden="true" />
      <div className="min-w-0 space-y-1">
        <p className="text-muted">Collect it at</p>
        <p className="font-semibold">{o.restaurant_name}</p>
        {o.restaurant_address && <p className="break-words">{o.restaurant_address}</p>}
        {o.restaurant_location && (
          <a href={directionsUrl(o.restaurant_location)} target="_blank" rel="noreferrer"
            className="inline-flex min-h-11 items-center gap-2 font-bold text-primary underline">
            <Navigation className="size-4 shrink-0" aria-hidden="true" /> Show it on the map
          </a>
        )}
      </div>
    </div>
  );
}

/** The rider's photo of what they handed over, for instance to a neighbour. It is only loaded when the customer asks for it. */
export function DeliveryPhoto({ order: o }: { order: Order }) {
  const api = useApi();
  const [open, setOpen] = useState(false);
  if (!o.photo_at) return null;
  return (
    <Card className="space-y-4 p-5 text-sm">
      <div className="flex flex-wrap items-center gap-3">
        <Camera className="size-6 shrink-0 text-primary" aria-hidden="true" />
        <div className="min-w-0 flex-1 basis-40">
          <p className="font-semibold">The rider took a photo</p>
          <p className="text-muted">{formatWhen(o.photo_at)}</p>
        </div>
        <Button variant="outline" className={cn("min-h-11", LONG_LABEL)} aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? "Hide the photo" : "Show the photo"}
        </Button>
      </div>
      {open && <PrivatePhoto id={["order", o.id, o.photo_at]} load={() => api.orders.photo(o.id)} alt="What the rider handed over" />}
    </Card>
  );
}

/** The newest request to our team about this order, also the one that the server opens after "I did not receive this order". */
export function OrderRequest({ order: o }: { order: Order }) {
  const api = useApi();
  const qc = useQueryClient();
  const mine = useQuery({
    queryKey: ["my-tickets"], queryFn: () => api.support.mine("customer"), networkMode: "always", enabled: Boolean(o.actions),
  });
  useEffect(() => { void qc.invalidateQueries({ queryKey: ["my-tickets"] }); }, [qc, o.id, o.status]);
  const request = mine.data?.find((t) => t.order_id === o.id); // the newest is the first
  if (!request) return null;
  return (
    <Card className="flex items-start gap-3 p-5 text-sm">
      <Headset className="size-6 shrink-0 text-primary" aria-hidden="true" />
      <div className="min-w-0 space-y-1">
        <p className="font-semibold">Your request {request.reference}</p>
        {request.status_label && <Badge tone="info">{request.status_label}</Badge>}
        {request.answer_text && <p className="text-muted">{request.answer_text}</p>}
        <Link href={`/support/${request.id}`} className="inline-flex min-h-11 items-center font-bold text-primary underline">Open your request</Link>
      </div>
    </Card>
  );
}

/** Kitchen (or package pickup), the customer's door and the rider (only shared while on this delivery). */
function livePins(o: Order, t: Tracking): MapPin[] {
  const pins: MapPin[] = [];
  if (t.pickup_location) pins.push({ point: t.pickup_location, kind: "kitchen", label: o.parcel ? "Pickup" : o.restaurant_name });
  if (t.dropoff_location) pins.push({ point: t.dropoff_location, kind: "home", label: o.parcel ? "Drop-off" : "You" });
  if (t.rider_location) pins.push({ point: t.rider_location, kind: "rider", label: riderName(o) });
  return pins;
}

/** Everything that happened to the order, in the server's words, the newest first. */
export function OrderHistory({ order: o }: { order: Order }) {
  const api = useApi();
  const qc = useQueryClient();
  const history = useQuery({
    queryKey: ["order-events", o.id], queryFn: () => api.orders.events(o.id), networkMode: "always",
    refetchInterval: isInProgress(o) ? 15_000 : false,
  });
  // The order has changed, so something has happened. Not everything changes the order, hence also the timer.
  useEffect(() => { void qc.invalidateQueries({ queryKey: ["order-events", o.id] }); }, [qc, o]);
  const events = history.data?.filter((e) => e.text);
  return (
    <Card className="space-y-4 p-5">
      <h2 className="font-semibold">What happened</h2>
      {events ? (
        events.length ? <EventList events={events} /> : <p className="text-sm text-muted">There is nothing to show yet.</p>
      ) : history.error ? (
        <ErrorState message={history.error.message} onRetry={() => history.refetch()} />
      ) : <Skeleton className="h-24" />}
    </Card>
  );
}

/** Steps stand out; notes (a new time, the rider at the shop) are quieter. */
function EventList({ events }: { events: OrderEvent[] }) {
  return (
    <ol className="space-y-3 border-l-2 border-border pl-4" aria-label="What happened, the newest first">
      {[...events].reverse().map((e, i) => {
        const note = e.kind === "note";
        return (
          <li key={e.id} className="relative">
            <span className={cn("absolute rounded-full", note ? "left-[calc(-1.25rem_-_1px)] top-1.5 size-2" : "left-[calc(-1.375rem_-_1px)] top-1 size-3", i === 0 ? "bg-primary" : "bg-border")}
              aria-hidden="true" />
            <p className={cn("text-sm", note ? "text-muted" : "font-semibold")}>{e.text}</p>
            <p className="text-xs text-muted"><time dateTime={e.at}>{formatWhen(e.at)}</time></p>
          </li>
        );
      })}
    </ol>
  );
}
