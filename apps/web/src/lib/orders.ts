import { formatDateTime, formatNaira, formatWhen, type Order, type OrderChange } from "@gudmeal/api-client";
import { serviceCopy } from "./services";

const OVER = new Set<Order["status"]>(["completed", "cancelled", "partially_refunded", "refunded"]);

/** It still moves on by itself, so the pages keep reading it. (One that nobody pays for is cancelled after a while.) */
export function isInProgress(o: Pick<Order, "status">): boolean {
  return !OVER.has(o.status);
}

/** A paid shop order for later: it waits, and goes to the shop in time for the chosen time. */
export function isWaitingForItsTime(o: Pick<Order, "status" | "parcel" | "waybill" | "scheduled_for">): boolean {
  return o.status === "paid" && Boolean(o.scheduled_for) && !o.parcel && !o.waybill;
}

/** A package or a waybill: it was booked, no shop makes it, and it goes to somebody else. */
export function isPackage(o: Pick<Order, "parcel" | "waybill">): boolean {
  return Boolean(o.parcel || o.waybill);
}

/** The customer collects it at the shop. (A waybill collected at a hub is a "pickup" too, but the address in it is the hub
 * where it was handed in.) */
export function isCollected(o: Pick<Order, "fulfillment" | "parcel" | "waybill">): boolean {
  return o.fulfillment === "pickup" && !isPackage(o);
}

/** What cancelling does with the money, for the question before it: whatever the customer may still cancel is paid back in
 * full. Null when nothing is paid. */
export function moneyBack(o: Pick<Order, "payment" | "breakdown" | "refund_total_kobo">): string | null {
  const kobo = o.breakdown.total_kobo - o.refund_total_kobo;
  if (o.payment.status !== "paid" || kobo <= 0) return null;
  return o.payment.provider === "group" ? "everyone gets back what they paid" : `${formatNaira(kobo)} is paid back to you`;
}

/** Something is sold out and waits for the customer's answer: it comes before everything else about the order. */
export function openQuestions(o: Pick<Order, "changes">): OrderChange[] {
  return o.changes?.filter((c) => c.state === "waiting") ?? [];
}

/** What an order is called: its shop, or who the package goes to. */
export function orderTitle(o: Pick<Order, "restaurant_name" | "parcel" | "waybill">): string {
  if (o.waybill) return `Waybill to ${o.waybill.recipient.name}`;
  return o.parcel ? `Package to ${o.parcel.dropoff.name}` : o.restaurant_name;
}

const PACKAGE_STEPS = ["Booked", "Rider found", "Heading to pickup", "On the way", "Delivered"] as const;

/** The steps of its timeline, in the words of its service; `reachedStep` says how far it is. Waybills send their own. */
export function orderSteps(o: Pick<Order, "parcel" | "vertical" | "fulfillment">): readonly string[] {
  if (o.parcel) return PACKAGE_STEPS;
  const { steps } = serviceCopy(o.vertical);
  return o.fulfillment === "pickup" ? [...steps.slice(0, 3), "Ready", "Collected"] : steps;
}

/**
 * How far it is in `orderSteps`: the last step that has happened. The server counts otherwise (1: it is paid, 2: accepted and
 * also being prepared), so its number would mark a step that is still to come. A half is between two steps: it is packed, and
 * no rider has it yet. Below 0 nothing has happened, because nobody has paid; at 5 everything has.
 */
export function reachedStep(o: Pick<Order, "status" | "parcel" | "fulfillment" | "progress" | "arrived_at_shop_at">): number {
  const { step } = o.progress;
  if (step <= 1) return step - 1;
  if (step > 3) return step;
  if (o.status === "picked_up" || o.status === "in_transit") return 3;
  if (o.parcel) return o.arrived_at_shop_at ? 2.5 : 2; // at the pickup, or on the way there
  if (o.status === "restaurant_accepted") return 1;
  if (step === 2) return 2;
  return o.fulfillment === "pickup" ? 3 : 2.5;
}

/** What `arrival` needs of an order; a group order has that much of it for everybody in the group. */
export type Timed = Pick<Order,
  "progress" | "fulfillment" | "waybill" | "estimated_delivery_at" | "promised_delivery_at" | "late" | "arrived_at_door_at">;

/**
 * When it should be there, which the server keeps up to date, and what was promised first when it comes later. Null when
 * there is nothing to say: before it is paid (that time is only from the price check), once it is ready to collect, the
 * rider is outside or it is over, and for waybills, which take days (WaybillPanel has their dates).
 */
export function arrival(o: Timed): { words: string; at: string; was: string | null } | null {
  const collect = o.fulfillment === "pickup";
  const { step } = o.progress;
  if (o.waybill || !o.estimated_delivery_at || o.arrived_at_door_at || step < 1 || step > (collect ? 2 : 4)) return null;
  return {
    words: collect ? "Ready about" : "Arrives about",
    at: formatWhen(o.estimated_delivery_at),
    was: o.late && o.promised_delivery_at ? formatWhen(o.promised_delivery_at) : null,
  };
}

/** "Thu 31 Dec, 1:00 PM", in Lagos. */
const withWeekday = (iso: string): string =>
  `${new Date(iso).toLocaleDateString("en-NG", { weekday: "short", timeZone: "Africa/Lagos" })} ${formatDateTime(iso)}`;

/** When a package that was booked for later is collected. Null once a rider has it, and for all else. */
export function pickupTime(o: Pick<Order, "parcel" | "scheduled_for" | "progress">): string | null {
  const { step } = o.progress; // 0: not paid, 1: booked, 2: a rider is on the way to it
  return o.parcel && o.scheduled_for && step >= 0 && step <= 2 ? withWeekday(o.scheduled_for) : null;
}

/** When an order for later is wanted, or a package is to be collected, as long as nobody has paid for it: then nothing else
 * says it yet. */
export function wantedTime(o: Pick<Order, "scheduled_for" | "progress">): string | null {
  return o.scheduled_for && o.progress.step === 0 ? withWeekday(o.scheduled_for) : null;
}

/** The rider's name, as far as we have it. */
export function riderName(o: Pick<Order, "rider" | "rider_name">): string {
  return o.rider?.name ?? o.rider_name ?? "Your rider";
}

/** What the rider who has the order is doing: "Musa is on the way to Ofada Hub". */
export function riderNews(
  o: Pick<Order, "status" | "parcel" | "restaurant_name" | "rider" | "rider_name" | "arrived_at_shop_at" | "arrived_at_door_at">,
): string {
  const rider = riderName(o);
  if (o.status === "rider_assigned") {
    return `${rider} is ${o.arrived_at_shop_at ? "at" : "on the way to"} ${o.parcel ? "the pickup" : o.restaurant_name}`;
  }
  if (o.arrived_at_door_at) return `${rider} is ${o.parcel ? "at the drop-off" : "outside"}`;
  return `${rider} is on the way to ${o.parcel ? o.parcel.dropoff.name : "you"}`;
}

/**
 * What the customer is told about the delivery (or collection) code, by who needs it: for a package, the recipient
 * gives it to the rider, so the sender must pass it on (as the app says).
 */
export function codeHint(o: Pick<Order, "parcel" | "waybill" | "fulfillment">): string {
  const waybill = o.waybill ?? null;
  if (waybill) {
    return waybill.last_mile === "door"
      ? `Send it to ${waybill.recipient.name}: they give it to the rider when the package arrives.`
      : `Send it to ${waybill.recipient.name}: they show it at ${waybill.destination_hub_name} to collect the package.`;
  }
  if (o.parcel) return `Send it to ${o.parcel.dropoff.name}: the rider needs it to complete the delivery. Yummy Chops will never ask for it by phone.`;
  if (o.fulfillment === "pickup") return "Show it at the shop when you collect your order. Yummy Chops will never ask for it by phone.";
  return "Share it only when you have your order. Yummy Chops will never ask for it by phone.";
}
