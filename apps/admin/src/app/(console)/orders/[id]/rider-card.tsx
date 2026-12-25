"use client";

import { ApiError, formatWhen, type AdminOrder, type Order, type OrderOffer } from "@gudmeal/api-client";
import { Badge, Button, Card, Dialog, ErrorState, Field, Input, Select, Skeleton, Textarea } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { Phone } from "lucide-react";
import { useState } from "react";
import { useApi } from "@/lib/api";
import { SAYS_SO } from "@/lib/asking";
import { useCan } from "@/lib/can";
import { useReadAgain, useStep } from "@/lib/step";

/** Until it is collected we look for a rider. What the team can do about it now is in `rider_actions`. */
const BEFORE_PICKUP = ["restaurant_accepted", "preparing", "ready_for_pickup", "rider_assigned"];

const ANSWER: Record<OrderOffer["status"], string> = {
  offered: "Asked, no answer yet", accepted: "Took it", declined: "Said no", expired: "Did not answer", cancelled: "Not needed any more", completed: "Delivered it",
};
const ENDED: Record<NonNullable<OrderOffer["by"]>, string> = {
  rider: "Gave it back", staff: "Taken off by our team", watch: "Taken off: they did not come", system: "Not needed any more",
};

/** Who brings it, who was asked, and what the team can do about it until it is collected. */
export function RiderCard({ order, offers = [], actions }: { order: Order; offers?: OrderOffer[]; actions?: AdminOrder["rider_actions"] }) {
  const can = useCan();
  const [taking, setTaking] = useState(false);
  const searching = BEFORE_PICKUP.includes(order.status);
  const { choose = false, take_off: takeOff = false } = actions ?? {};
  const { rider_changes: changes = 0, dispatch_attempts: searches = 0 } = order;
  return (
    <Card className="space-y-4 p-5 text-sm">
      <h2 className="font-semibold">Rider</h2>
      {order.rider_name ? (
        <div className="space-y-1">
          <p className="break-words"><strong>{order.rider_name}</strong>{order.rider_vehicle && `, ${order.rider_vehicle}`}</p>
          {order.rider_phone && (
            <a href={`tel:${order.rider_phone}`} className="inline-flex min-h-11 items-center gap-1 font-semibold text-primary-strong">
              <Phone className="size-4 shrink-0" aria-hidden="true" /> {order.rider_phone}
            </a>
          )}
        </div>
      ) : searching && order.search_since ? (
        <p>
          No rider yet. We have been looking since {formatWhen(order.search_since)}
          {searches > 0 && `, and ${searches === 1 ? "1 search" : `${searches} searches`} found nobody`}.
        </p>
      ) : <p className="text-muted">No rider.</p>}
      {changes > 0 && <p>{changes === 1 ? "1 rider had it before" : `${changes} riders had it before`} and did not collect it.</p>}
      {(choose || takeOff) && order.trip_id && <p className="text-muted">This order is part of a trip: a change counts for every order of it that is still at its shop.</p>}
      {takeOff && <Button variant="outline" className="min-h-11" onClick={() => setTaking(true)}>Take rider off</Button>}
      {choose && can("riders:manage") && <ChooseRider order={order} />}
      {offers.length > 0 && (
        <div className="space-y-2 border-t border-border pt-4">
          <h3 className="font-semibold">Riders who were asked</h3>
          <ul className="space-y-2">
            {offers.map((offer) => (
              <li key={offer.id} className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <span className="text-muted">{formatWhen(offer.offered_at)}</span>
                <strong className="min-w-0 break-words">{offer.rider_name ?? "A rider"}</strong>
                <Badge tone={["accepted", "completed"].includes(offer.status) ? "success" : "neutral"}>
                  {(offer.status === "cancelled" && offer.by && ENDED[offer.by]) || ANSWER[offer.status] || offer.status}
                </Badge>
                {!!offer.distance_km && <span className="text-muted">{offer.distance_km.toFixed(1)} km from the pickup</span>}
                {offer.reason && <span className="w-full break-words text-muted">“{offer.reason}”</span>}
              </li>
            ))}
          </ul>
        </div>
      )}
      {taking && <TakeOffDialog order={order} onClose={() => setTaking(false)} />}
    </Card>
  );
}

function TakeOffDialog({ order, onClose }: { order: Order; onClose: () => void }) {
  const api = useApi();
  const readAgain = useReadAgain();
  const [reason, setReason] = useState("");
  const take = useStep(() => api.admin.unassignRider(order.id, reason.trim()), () => { onClose(); return readAgain(); });
  return (
    <Dialog open onClose={onClose} title={`Take ${order.rider_name ?? "the rider"} off?`} footer={
      <div className="flex flex-wrap justify-end gap-2">
        <Button variant="ghost" className="min-h-11" onClick={onClose}>Cancel</Button>
        <Button variant="danger" className="min-h-11" loading={take.busy} disabled={reason.trim().length < 3} onClick={() => take.run()}>Take rider off</Button>
      </div>
    }>
      <div className="space-y-4">
        <p className="text-sm">
          They hear that they do not need to collect order #{order.short_code} any more. We tell the shop and the customer, and look for another rider.
        </p>
        <Field label="Reason (required)" htmlFor="off-why"><Textarea id="off-why" value={reason} maxLength={300} onChange={(e) => setReason(e.target.value)} /></Field>
        {take.error && <ErrorState message={take.error.message} />}
      </div>
    </Dialog>
  );
}

function ChooseRider({ order }: { order: Order }) {
  const api = useApi();
  const readAgain = useReadAgain();
  const riders = useQuery({ queryKey: ["riders"], queryFn: () => api.admin.riders(), ...SAYS_SO });
  const [uid, setUid] = useState("");
  const [reason, setReason] = useState("");
  const [sure, setSure] = useState(false);
  const assign = useStep(
    (anyway: boolean) => api.admin.assignRider(order.id, uid, reason.trim() || undefined, anyway || undefined),
    () => { setUid(""); setReason(""); setSure(false); return readAgain(); },
  );
  if (riders.isLoading) return <Skeleton className="h-24" />;
  if (!riders.data) return <ErrorState message={riders.error?.message ?? "Unavailable"} onRetry={() => riders.refetch()} />;

  const list = riders.data.filter((r) => r.status === "active" && r.uid !== order.rider_id)
    .sort((a, b) => Number(b.is_online) - Number(a.is_online) || a.active_order_ids.length - b.active_order_ids.length);
  const rider = list.find((r) => r.uid === uid); // none any more when they got it, or were suspended
  const { error } = assign;
  const against = rider && error instanceof ApiError && error.code === "rider_not_suitable" ? error : null;
  const problems = against && Array.isArray(against.details.problems) ? against.details.problems.map(String) : [];
  const wrong = reason.trim().length > 0 && reason.trim().length < 3;
  return (
    <div className="space-y-3 border-t border-border pt-4">
      <h3 className="font-semibold">{order.rider_id ? "Change rider" : "Choose a rider"}</h3>
      {list.length === 0 ? <p className="text-muted">There is no other active rider.</p> : (
        <>
          <Select value={rider?.uid ?? ""} disabled={assign.busy} onChange={(e) => { assign.clear(); setUid(e.target.value); }} aria-label="Rider">
            <option value="">Choose a rider…</option>
            {list.map((r) => <option key={r.uid} value={r.uid}>{r.name} · {r.vehicle} · {r.is_online ? "online" : "offline"} · {r.active_order_ids.length} active</option>)}
          </Select>
          <Field label="Reason (optional)" htmlFor="rider-why" error={wrong ? "Write at least 3 characters, or nothing." : undefined}>
            <Input id="rider-why" value={reason} maxLength={300} onChange={(e) => setReason(e.target.value)} />
          </Field>
          {against ? (
            <div role="alert" className="space-y-2 rounded-md bg-accent-soft p-3">
              {/* The server's message names the reasons too; as a list they are easier to read. */}
              <p className="font-semibold">{problems.length > 0 ? `${rider?.name} may not be right for this delivery` : against.message}</p>
              <ul className="list-disc pl-5">{problems.map((problem) => <li key={problem}>{problem}</li>)}</ul>
              <Button variant="outline" className="min-h-11" disabled={assign.busy} onClick={() => setSure(true)}>Assign anyway</Button>
            </div>
          ) : error && !sure && <ErrorState message={error.message} />}
          {!against && (
            <Button variant="secondary" className="min-h-11" disabled={!rider || wrong} loading={assign.busy} onClick={() => assign.run(false)}>
              {order.rider_id ? "Change rider" : "Assign rider"}
            </Button>
          )}
        </>
      )}
      {sure && rider && (
        <Dialog open onClose={() => setSure(false)} title={`Give it to ${rider.name} anyway?`} footer={
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="ghost" className="min-h-11" onClick={() => setSure(false)}>Go back</Button>
            <Button variant="danger" className="min-h-11" loading={assign.busy} disabled={wrong} onClick={() => assign.run(true)}>Yes, assign them</Button>
          </div>
        }>
          <div className="space-y-3 text-sm">
            {problems.length > 0 && <ul className="list-disc pl-5">{problems.map((problem) => <li key={problem}>{problem}</li>)}</ul>}
            <p>They get the job without being asked first. Call them, so that they know.</p>
            {error && !against && <ErrorState message={error.message} />}
          </div>
        </Dialog>
      )}
    </div>
  );
}
