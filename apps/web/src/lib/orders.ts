import type { Order } from "@gudmeal/api-client";

/**
 * Whether the customer may cancel this order themselves. It follows the API (`OrdersService.cancel_by_customer`) and
 * the app's Cancel button: before it is paid or accepted by the shop, a same-city package until a rider is assigned,
 * and a waybill until the package has been picked up or dropped off. A waybill's rider jobs (legs) are not cancelled
 * on their own.
 */
export function customerCanCancel(o: Pick<Order, "status" | "parcel" | "waybill" | "leg_kind">): boolean {
  if (o.leg_kind) return false;
  if (["draft", "pending_payment", "submitted_to_restaurant"].includes(o.status)) return true;
  const waybill = o.waybill ?? null;
  if (waybill) return o.status === "paid" && [null, "awaiting_dropoff", "pickup_scheduled"].includes(waybill.stage);
  return Boolean(o.parcel) && ["paid", "ready_for_pickup"].includes(o.status);
}

/**
 * What the customer is told about the delivery (or collection) code, by who needs it: for a package, the recipient
 * gives it to the rider, so the sender must pass it on (as the app says).
 */
export function codeHint(o: Pick<Order, "parcel" | "waybill">): string {
  const waybill = o.waybill ?? null;
  if (waybill) {
    return waybill.last_mile === "door"
      ? `Send it to ${waybill.recipient.name}: they give it to the rider when the package arrives.`
      : `Send it to ${waybill.recipient.name}: they show it at ${waybill.destination_hub_name} to collect the package.`;
  }
  if (o.parcel) return `Send it to ${o.parcel.dropoff.name}: the rider needs it to complete the delivery. Yummy Chops will never ask for it by phone.`;
  return "Share it only when you have your order. Yummy Chops will never ask for it by phone.";
}
