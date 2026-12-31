"use client";

import { idempotentCalls } from "@gudmeal/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { goToPaymentPage } from "@/components/payment-page";
import { useApi } from "@/lib/api";

/**
 * A package is booked: opens the page to pay on. The form does not stay, because a change in it would be a second booking and
 * leave this one behind, unpaid. When paying can't start now, or they come back from that page, the booking's own page opens:
 * it offers to pay again.
 */
export function usePayForBooking(): (orderId: string) => Promise<void> {
  const api = useApi();
  const qc = useQueryClient();
  const router = useRouter();
  const [sendCheckout] = useState(() => idempotentCalls("checkout"));
  const [paying, setPaying] = useState<string | null>(null);
  // A browser may keep the form as it was left, with a button that is busy for ever, and show it again.
  useEffect(() => {
    if (!paying) return;
    const back = () => router.replace(`/orders/${paying}`);
    window.addEventListener("pageshow", back);
    return () => window.removeEventListener("pageshow", back);
  }, [paying, router]);

  return async (orderId) => {
    try {
      const payment = await sendCheckout({ order: orderId }, (key) => api.orders.checkout(orderId, key));
      setPaying(orderId);
      goToPaymentPage(payment);
    } catch {
      void qc.invalidateQueries({ queryKey: ["orders"] });
      router.replace(`/orders/${orderId}`);
    }
  };
}
