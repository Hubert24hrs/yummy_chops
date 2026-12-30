import { formatNaira, type Refund, type RefundParts, type RefundThing, type Tone } from "@gudmeal/api-client";

/** How far a refund is, in words. `it`: after "The refund of ₦5,500". */
export const REFUND_STATUS: Record<string, { label: string; tone: Tone; it: string }> = {
  requested: { label: "Waits for a decision", tone: "warning", it: "waits for a decision" },
  approved: { label: "Approved", tone: "progress", it: "is approved" },
  processing: { label: "On its way", tone: "progress", it: "is on its way" },
  needs_attention: { label: "Needs bank details", tone: "danger", it: "needs the customer's bank details" },
  failed: { label: "Did not go through", tone: "danger", it: "did not go through" },
  succeeded: { label: "Paid back", tone: "success", it: "was paid back" },
  rejected: { label: "Not approved", tone: "neutral", it: "was not approved" },
  called_off: { label: "Called off: the money had gone back another way", tone: "neutral", it: "was called off: the money had gone back another way" },
};

/** Who asked for a refund or decided about it, when it was nobody of the team. */
const WHO: Record<string, string> = {
  customer: "the customer", restaurant: "the shop", rider: "the rider", system: "the system", provider: "the customer's bank", staff: "our team",
};
/** The same in words, for everybody; nothing when nobody did. `me`: who is signed in. */
export const byWhom = (uid: string | null | undefined, name: string | null | undefined, me: string | undefined) =>
  uid && (uid === me ? "you" : name || WHO[uid] || "our team");

/** Who bears a refund. */
export const BEARER: Record<string, string> = { platform: "Yummy Chops", restaurant: "The shop" };

const PARTS: [part: keyof RefundParts, name: string][] = [["food", "Items"], ["delivery", "Delivery"], ["service", "Service fees"], ["vat", "VAT"]];

/** What a refund is made of: "Items ₦5,500 · Delivery ₦800". Nothing for one that the server does not know it of. */
export const inParts = (parts: RefundParts | null | undefined): string =>
  PARTS.filter(([part]) => parts?.[part]).map(([part, name]) => `${name} ${formatNaira(parts?.[part])}`).join(" · ");

/** Which things a refund is about: "2 × Jollof rice, 1 × Chapman". Nothing when it is not about single things, or an older server
 * does not say it. */
export const namesOf = (things: RefundThing[] | undefined): string => (things ?? []).map((t) => `${t.quantity} × ${t.name}`).join(", ");

/** What else went back for the same order, or may: "Also for this order: ₦2,500 paid back for 1 × Chapman (Something was
 * missing)". Whoever agrees to a refund has to see it. */
export function alsoBack({ others = [] }: Pick<Refund, "others">): string {
  const each = others.map((r) => [
    formatNaira(r.amount_kobo), SO_FAR[r.status] ?? r.status.replaceAll("_", " "), namesOf(r.things) && `for ${namesOf(r.things)}`, r.reason_label && `(${r.reason_label})`,
  ].filter(Boolean).join(" "));
  return each.length ? `Also for this order: ${each.join("; ")}` : "";
}
const SO_FAR: Record<string, string> = {
  requested: "requested", approved: "approved", processing: "on its way back", needs_attention: "not sent yet", failed: "not sent yet", succeeded: "paid back",
};

/** What others are paid besides, although the order earned them nothing. */
export const paidAllTheSame = ({ shop_kobo = 0, rider_kobo = 0 }: Pick<Refund, "shop_kobo" | "rider_kobo">): string[] => [
  ...(shop_kobo > 0 ? [`The shop is paid ${formatNaira(shop_kobo)} all the same.`] : []),
  ...(rider_kobo > 0 ? [`The rider is paid ${formatNaira(rider_kobo)} all the same.`] : []),
];
