import type { Tone } from "@gudmeal/api-client";

type Words = Record<string, { label: string; tone: Tone }>;

/** How far a payment is. */
export const PAYMENT_STATUS: Words = {
  flagged: { label: "Flagged", tone: "danger" }, succeeded: { label: "Paid", tone: "success" }, pending: { label: "On its way", tone: "progress" },
  initialized: { label: "Not paid yet", tone: "neutral" }, failed: { label: "Did not go through", tone: "warning" }, abandoned: { label: "Not paid", tone: "neutral" },
};

/** Whether an order is paid (`order.payment`). `pending`: a payment was started, which says nothing about the money yet. */
export const ORDER_PAYMENT: Words = {
  unpaid: { label: "Not paid yet", tone: "neutral" }, pending: { label: "Not paid yet", tone: "neutral" }, paid: { label: "Paid", tone: "success" },
  failed: { label: "Did not go through", tone: "warning" }, refunded: { label: "Paid back", tone: "neutral" }, partially_refunded: { label: "Paid back in part", tone: "neutral" },
};
