import type { StartedPayment } from "@gudmeal/api-client";
import { cn } from "@gudmeal/ui";
import { CreditCard } from "lucide-react";

const PAID_TOGETHER_KEY = "gudmeal.checkout.orders.v1";

/**
 * One payment for several orders (one per shop) comes back to /checkout/callback with the first order's id only. The
 * browser remembers which orders the payment covers, so the return page can show all of them.
 */
function rememberPaidTogether(reference: string, orderIds: string[]): void {
  try {
    if (orderIds.length > 1) window.sessionStorage.setItem(PAID_TOGETHER_KEY, JSON.stringify({ reference, orderIds }));
    else window.sessionStorage.removeItem(PAID_TOGETHER_KEY);
  } catch {
    /* storage unavailable: the return page still verifies the payment and shows the first order */
  }
}

/** The orders one payment covered, when it covered more than one (see `rememberPaidTogether`). */
export function ordersPaidTogether(reference: string | null): string[] {
  try {
    const saved = JSON.parse(window.sessionStorage.getItem(PAID_TOGETHER_KEY) ?? "null") as { reference: string; orderIds: string[] } | null;
    return saved && reference && saved.reference === reference && Array.isArray(saved.orderIds) ? saved.orderIds : [];
  } catch {
    return [];
  }
}

/** Opens the secure page where the customer pays: for one order, several shops' orders, a group order or Plus. */
export function goToPaymentPage(payment: StartedPayment & { order_ids?: string[] }): void {
  rememberPaidTogether(payment.reference, payment.order_ids ?? []);
  window.location.assign(payment.authorization_url);
}

/** How customers pay, in a line. */
export function HowToPay({ className }: { className?: string }) {
  return (
    <p className={cn("flex items-center gap-4", className)}>
      <CreditCard className="size-6 shrink-0" aria-hidden="true" />
      Card, bank transfer or USSD on a secure payment page
    </p>
  );
}
