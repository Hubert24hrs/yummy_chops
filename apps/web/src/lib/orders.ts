import { formatDateTime, formatWhen, type Order, type OrderChange } from "@gudmeal/api-client";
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

/** The steps of its timeline, in the words of its service; `progress.step` says which one it is at. Waybills send their own. */
export function orderSteps(o: Pick<Order, "parcel" | "vertical" | "fulfillment">): readonly string[] {
  if (o.parcel) return PACKAGE_STEPS;
  const { steps } = serviceCopy(o.vertical);
  return o.fulfillment === "pickup" ? [...steps.slice(0, 3), "Ready", "Collected"] : steps;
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

/** When a package that was booked for later is collected: "Thu 28 Dec, 10:00 AM". Null once a rider has it, and for all else. */
export function pickupTime(o: Pick<Order, "parcel" | "scheduled_for" | "progress">): string | null {
  const { step } = o.progress; // 1: booked, 2: a rider is on the way to it
  if (!o.parcel || !o.scheduled_for || step < 1 || step > 2) return null;
  const day = new Date(o.scheduled_for).toLocaleDateString("en-NG", { weekday: "short", timeZone: "Africa/Lagos" });
  return `${day} ${formatDateTime(o.scheduled_for)}`;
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
