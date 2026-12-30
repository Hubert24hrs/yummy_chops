import type { MyTicket, Order, TicketCategory, TicketMessage } from "@gudmeal/api-client";
import { isPackage } from "./orders";

/** What somebody can ask our team about, in words to choose from. The server has its own for a request that was sent. */
const WORDS: Record<TicketCategory, string> = {
  missing_item: "Something is missing",
  wrong_order: "I got the wrong thing",
  damaged: "Damaged or spilled",
  quality: "Bad or spoiled food",
  substitution: "Something was replaced",
  late_delivery: "It came late",
  not_received: "I did not receive it",
  payment: "Payment or refund",
  rider: "About the rider",
  shop: "About the shop",
  account: "My account",
  other: "Something else",
};

/** What is asked about the things of the order, for the problems that are about things. */
const WHICH: Partial<Record<TicketCategory, string>> = {
  missing_item: "What is missing?",
  wrong_order: "Which things are wrong?",
  damaged: "What is damaged or spilled?",
  quality: "What was not good?",
  substitution: "What was replaced?",
};

/** The question about the things of an order, when it is about things and the order has some to choose from. */
export function whichThings(category: TicketCategory, order: Order | null): string | null {
  return order && !isPackage(order) && order.lines.length > 0 ? WHICH[category] ?? null : null;
}

export interface Problem { id: TicketCategory; label: string }

/** What can be wrong with an order as it is now, the most likely first; without an order, what needs none. */
export function problemsWith(order: Order | null): Problem[] {
  return (Object.keys(WORDS) as TicketCategory[]).filter((id) => fits(id, order)).map((id) => ({ id, label: labelFor(id, order) }));
}

/** Something for later can't be late before its time. */
const isEarly = (o: Order) => Boolean(o.scheduled_for) && Date.parse(o.scheduled_for!) > Date.now();

/** They have it, also when some of the money went back since. (The step does not say it: a waybill that has arrived is at
 * step 4 of its own, and an order has none while money is on its way back.) */
const came = (o: Order) => Boolean(o.delivered_at ?? o.completed_at) || o.status === "delivered" || o.status === "completed";

function fits(id: TicketCategory, o: Order | null): boolean {
  if (!o) return ["payment", "rider", "shop", "account", "other"].includes(id);
  const { step } = o.progress; // below 0: called off or under review, 0: not paid yet
  switch (id) {
    case "missing_item": case "wrong_order": case "quality": case "substitution": return came(o) && !isPackage(o);
    case "damaged": return came(o);
    case "late_delivery": return step > 0 && (o.fulfillment === "delivery" || Boolean(o.waybill)) && !isEarly(o);
    case "not_received": return Boolean(o.actions?.not_received);
    case "rider": return Boolean(o.rider ?? o.rider_name ?? o.waybill) && step !== 0;
    case "shop": return step !== 0 && !isPackage(o);
    case "payment": case "other": return true;
    case "account": return false;
  }
}

function labelFor(id: TicketCategory, o: Order | null): string {
  if (o && id === "late_delivery" && !came(o)) return "It is late";
  if (o && id === "not_received" && isPackage(o)) return "It did not arrive"; // it went to somebody else
  if (o && id === "quality" && (o.vertical ?? "food") !== "food") return "Not good, or not fresh";
  return WORDS[id];
}

/** What was written since they asked. An answer from before conversations were kept has only the last thing that we said. */
export function written(t: MyTicket): TicketMessage[] {
  return t.messages ?? (t.resolution ? [{ at: t.updated_at, from: "team", text: t.resolution }] : []);
}

/** Our team has taken it up or written back. The notice that we have the request is no answer, and neither is that it is
 * urgent now: the server says so by itself when nobody of us has answered in time. */
export function isAnswered(t: MyTicket): boolean {
  return ["in_progress", "resolved", "closed"].includes(t.status) || written(t).some((m) => m.from === "team");
}
