import type { SupportTicket, Tone, WatchAlert } from "@gudmeal/api-client";

/** How urgent a request or an alert is. */
export const PRIORITY: Record<SupportTicket["priority"], { label: string; tone: Tone }> = {
  urgent: { label: "Urgent", tone: "danger" }, high: { label: "High", tone: "warning" }, normal: { label: "Normal", tone: "info" }, low: { label: "Low", tone: "neutral" },
};

export const STATUS_TONE: Record<SupportTicket["status"], Tone> = { open: "warning", in_progress: "progress", escalated: "danger", resolved: "success", closed: "neutral" };

/** Who asked, after their name or instead of it. */
const ASKED: Record<NonNullable<SupportTicket["opened_by_role"]>, [role: string, unnamed: string]> = {
  customer: ["customer", "A customer"], rider: ["rider", "A rider"], shop: ["shop", "A shop"], team: ["our team", "Somebody of our team"],
};

/** The server's words for how far a request is, for the answers that come without them. */
const STATUS_WORDS: Record<SupportTicket["status"], string> = {
  open: "Waiting for our team", in_progress: "Our team is on it", escalated: "Passed on to a senior member of our team", resolved: "Solved", closed: "Closed",
};

/** What a request is about, and how far it is. */
export const aboutWhat = (t: SupportTicket): string => t.category_label ?? t.category.replaceAll("_", " ");
export const howFar = (t: Pick<SupportTicket, "status" | "status_label">): string => t.status_label ?? STATUS_WORDS[t.status];
export const numberOf = (t: { reference?: string | null }): string => t.reference ?? "Request";
export const isEnded = (t: SupportTicket): boolean => t.status === "resolved" || t.status === "closed";

/** "Ada Obi (customer)", or "A customer". */
export function whoAsked(t: SupportTicket): string {
  const [role, unnamed] = ASKED[t.opened_by_role ?? "customer"] ?? ASKED.customer;
  return t.opened_by_name ? `${t.opened_by_name} (${role})` : unnamed;
}

/** What they wrote first. A rider's emergency starts with a mark for the server; here the page says that it is one. */
export const firstWords = (t: SupportTicket): string => (t.emergency ? t.description.replace("[EMERGENCY] ", "") : t.description);

/** Since when a request is overdue: the first of its two times that has passed. Null when none has by this computer's clock,
 * which may be behind the server's. */
export function overdueSince(t: Pick<SupportTicket, "answer_due_at" | "solve_due_at">, now = Date.now()): string | null {
  const passed = [t.answer_due_at, t.solve_due_at].filter((at): at is string => !!at && Date.parse(at) <= now);
  return passed.sort((a, b) => Date.parse(a) - Date.parse(b))[0] ?? null;
}

/** An alert or an incident is kept as a request too (category "operations"): this is how the card of an alert reads one. */
export const asAlert = (t: SupportTicket, now = Date.now()): WatchAlert => ({
  id: t.id, rule: t.rule ?? "", title: t.title ?? aboutWhat(t), text: t.description, priority: t.priority === "low" ? "normal" : t.priority,
  status: t.status === "closed" ? "resolved" : t.status, minutes: Math.max(0, Math.floor((now - Date.parse(t.created_at)) / 60_000)), created_at: t.created_at,
  order_id: t.order_id, order_code: t.order_code ?? null, assigned_name: t.assigned_name ?? null, resolution: t.resolution, notes: t.notes ?? [],
  shop: t.restaurant_id ? { id: t.restaurant_id, name: t.restaurant_name ?? "the shop", phone: null } : null,
  rider: t.rider_id ? { id: t.rider_id, name: t.rider_name ?? "the rider", phone: null } : null,
});
