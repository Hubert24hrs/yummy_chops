import type { PersonalNotice } from "@gudmeal/api-client";

/** The page that a notice is about, at the shop it came for (`rid`: the shop on the screen, when the notice does not say). An
 * answer of our team is under Help, a customer's complaint under Complaints, the bank account under Business. An order can be the
 * reason for a notice about the menu: its last one was sold.
 * public/notices-sw.js knows the same pages. */
export function noticePath({ kind, data }: Pick<PersonalNotice, "kind" | "data">, rid: string): string {
  const shop = `/r/${data.restaurant_id || rid}`;
  if (kind === "support") return `${shop}/help${data.ticket_id ? `/${data.ticket_id}` : ""}`;
  if (kind === "business") return `${shop}/business`;
  if (data.ticket_id) return `${shop}/complaints`;
  if (data.about === "menu") return `${shop}/menu`;
  return `${shop}/orders${data.order_id ? `?order=${data.order_id}` : ""}`;
}
