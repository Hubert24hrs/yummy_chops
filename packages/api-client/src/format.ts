import type { OrderStatus } from "./types";

/** 1_000_000 kobo → "₦10,000"; keeps kobo when present ("₦1,500.50"). */
export function formatNaira(kobo: number | null | undefined): string {
  if (kobo === null || kobo === undefined || Number.isNaN(kobo)) return "—";
  const negative = kobo < 0;
  const abs = Math.abs(Math.round(kobo));
  const whole = Math.floor(abs / 100);
  const frac = abs % 100;
  const body = whole.toLocaleString("en-NG");
  return `${negative ? "-" : ""}₦${body}${frac ? `.${String(frac).padStart(2, "0")}` : ""}`;
}

export const nairaToKobo = (naira: number): number => Math.round(naira * 100);

/** Browsers write "2:20 pm" for Nigeria; our server's texts and the apps say "2:20 PM", often on the same page. */
const upperCasePm = (time: string): string => time.replace(/\b[ap]m\b/, (m) => m.toUpperCase());

/** "2:20 PM", in Lagos. */
export function formatTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  return upperCasePm(
    new Date(iso).toLocaleTimeString("en-NG", { hour: "numeric", minute: "2-digit", hour12: true, timeZone: "Africa/Lagos" }),
  );
}

/** "25 Dec, 2:20 PM", in Lagos. */
export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  return upperCasePm(new Date(iso).toLocaleString("en-NG", {
    day: "numeric", month: "short", hour: "numeric", minute: "2-digit", hour12: true, timeZone: "Africa/Lagos",
  }));
}

/** "1:00 PM" when it is today in Lagos, "25 Dec, 1:00 PM" on any other day (scheduled orders). */
export function formatWhen(iso: string | null | undefined, now: Date = new Date()): string {
  if (!iso) return "—";
  const day = (d: Date) => d.toLocaleDateString("en-CA", { timeZone: "Africa/Lagos" });
  return day(new Date(iso)) === day(now) ? formatTime(iso) : formatDateTime(iso);
}

/** A calendar day ("2026-11-02") → "2 Nov". Never MM-DD: Nigerian readers take "11-02" as 11 February. */
export function formatDayLabel(isoDate: string): string {
  const [y, m, d] = isoDate.slice(0, 10).split("-").map(Number);
  if (!y || !m || !d) return isoDate;
  return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString("en-NG", { day: "numeric", month: "short", timeZone: "UTC" });
}

/** The calendar day in Lagos as a date field has it ("2026-12-24"), or some days after or (negative) before it. */
export function lagosDay(at: Date = new Date(), days = 0): string {
  return new Date(at.getTime() + 36e5 + days * 864e5).toISOString().slice(0, 10); // Lagos is UTC+1 all year
}

/** A statement's days: "18 Dec – 24 Dec". It ends at the midnight after its last day. */
export function formatPeriod(startIso: string, endIso: string): string {
  const first = formatDayLabel(lagosDay(new Date(startIso)));
  const last = formatDayLabel(lagosDay(new Date(new Date(endIso).getTime() - 1)));
  return first === last ? first : `${first} – ${last}`;
}

export type Tone = "neutral" | "info" | "progress" | "success" | "warning" | "danger";

export const ORDER_STATUS: Record<OrderStatus, { label: string; tone: Tone }> = {
  draft: { label: "Draft", tone: "neutral" },
  pending_payment: { label: "Awaiting payment", tone: "warning" },
  paid: { label: "Paid", tone: "info" },
  submitted_to_restaurant: { label: "New order", tone: "info" },
  restaurant_accepted: { label: "Accepted", tone: "progress" },
  preparing: { label: "Preparing", tone: "progress" },
  ready_for_pickup: { label: "Ready", tone: "progress" },
  rider_assigned: { label: "Rider assigned", tone: "progress" },
  picked_up: { label: "Picked up", tone: "progress" },
  in_transit: { label: "On the way", tone: "progress" },
  delivered: { label: "Delivered", tone: "success" },
  completed: { label: "Completed", tone: "success" },
  cancelled: { label: "Cancelled", tone: "danger" },
  refund_pending: { label: "Refund pending", tone: "warning" },
  partially_refunded: { label: "Partially refunded", tone: "warning" },
  refunded: { label: "Refunded", tone: "neutral" },
  disputed: { label: "Under review", tone: "danger" },
};

export const TRACKING_STEPS = ["Order placed", "Accepted", "Preparing", "On the way", "Delivered"] as const;
