import { formatDayLabel, type DeliveryAddress, type Order, type ParcelDetails } from "@gudmeal/api-client";
import { Phone } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

/** What kind of order it is, when it is not simply one that a rider brings from a shop: a group's, one that the customer
 * collects, or one of several in a trip. For a package also who hands it over and who gets it, and for one to another city
 * where it is now. */
export function Kind({ order: o }: { order: Order }) {
  const { parcel: p, waybill: w } = o;
  if (w) {
    return (
      <div className="space-y-2">
        <p className="font-semibold">A waybill: a package to another city</p>
        {w.tracking_code && <Fact what="Tracking number"><strong>{w.tracking_code}</strong></Fact>}
        <Fact what="Now"><strong>{o.progress.label}</strong></Fact>
        <Fact what="What it is">{goods(w)}, {w.weight_kg} kg</Fact>
        <Fact what="Carrier">{w.carrier_name}{w.trip_reference && `, trip ${w.trip_reference}`}</Fact>
        <Fact what="Hubs">{w.origin_hub_name} → {w.destination_hub_name}</Fact>
        <Fact what="Should arrive">{[...new Set([w.eta_from, w.eta_to])].map(formatDayLabel).join(" to ")}</Fact>
        <Somebody what="Handed over by" who={w.sender} where={w.first_mile === "pickup" ? place(w.sender, w.origin_city_name) : `At the hub: ${w.origin_hub_name}`} />
        {w.first_mile_order_id && <Job id={w.first_mile_order_id}>The rider who collects it</Job>}
        <Somebody what="Who gets it" who={w.recipient}
          where={w.last_mile === "door" ? place(w.recipient, w.destination_city_name) : `At the hub: ${w.destination_hub_name}, ${w.destination_hub_address}`} />
        {w.last_mile_order_id && <Job id={w.last_mile_order_id}>The rider who brings it</Job>}
      </div>
    );
  }
  if (p) {
    return (
      <div className="space-y-2">
        <p className="font-semibold">{o.leg_of ? "A rider's job for a waybill" : "A package"}</p>
        {o.leg_of && <Job id={o.leg_of}>The waybill itself, with its money</Job>}
        <Fact what="What it is">{goods(p)}</Fact>
        <Somebody what="Handed over by" who={p.pickup} where={place(p.pickup, p.pickup.city)} />
        <Somebody what="Who gets it" who={p.dropoff} where={place(p.dropoff, p.dropoff.city)} door={doorOf(o.delivery_address)} />
      </div>
    );
  }
  const special = [
    o.paid_by_shares ? "A group order: each friend pays their own part." : o.group_order_id && "A group order.",
    o.fulfillment === "pickup" && "The customer collects it at the shop.",
    o.trip_id && "Part of a trip: one rider brings several orders of this customer together.",
  ].filter(Boolean);
  return special.length > 0 && <p className="font-semibold">{special.join(" ")}</p>;
}

const goods = ({ size, category, description }: Pick<ParcelDetails, "size" | "category" | "description">) =>
  [size, category !== "other" && category, description && `“${description}”`].filter(Boolean).join(", ");
const place = (at: { line1?: string | null; area?: string | null }, city: string) => [at.line1, at.area, city].filter(Boolean).join(", ");
/** Which door it is, and the gate to use, as the rider reads it. The customer can still say so after the order. */
export const doorOf = (at: DeliveryAddress | null) => [at?.building, at?.estate, at?.gate && `Gate: ${at.gate}`].filter(Boolean).join(", ");

function Fact({ what, children }: { what: string; children: ReactNode }) {
  return <p><span className="text-muted">{what}: </span>{children}</p>;
}

function Job({ id, children }: { id: string; children: string }) {
  return <p><Link href={`/orders/${id}`} className="inline-flex min-h-11 items-center font-semibold text-primary-strong">{children}</Link></p>;
}

function Somebody({ what, who, where, door }: { what: string; who: { name: string; phone: string; instructions?: string | null }; where: string; door?: string }) {
  return (
    <div>
      <Fact what={what}><strong>{who.name}</strong></Fact>
      <p>{where}</p>
      {door && <p>{door}</p>}
      {who.instructions && <p className="text-muted">“{who.instructions}”</p>}
      <a href={`tel:${who.phone}`} className="inline-flex min-h-11 items-center gap-1 font-semibold text-primary-strong">
        <Phone className="size-4 shrink-0" aria-hidden="true" /> Call {who.name}: {who.phone}
      </a>
    </div>
  );
}
