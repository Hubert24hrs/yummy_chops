"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { isInProgress } from "@/lib/orders";

/**
 * For a guest whose order is still on its way, before they sign in: it does not come along to an account they already have
 * (ADR-0032), nor does the code for the rider. `saving`: where they make this guest an account, which keeps it.
 */
export function GuestOrders({ saving = false }: { saving?: boolean }) {
  const api = useApi();
  const { isGuest } = useAuth();
  const orders = useQuery({
    queryKey: ["orders", "latest"], queryFn: () => api.orders.list(10), enabled: Boolean(isGuest), networkMode: "always",
  });
  const codes = (orders.data ?? []).filter(isInProgress).map((o) => `#${o.short_code}`);
  // When they can't be read there may be one all the same.
  if (!isGuest || (codes.length === 0 && (saving || !orders.isError))) return null;
  const many = codes.length > 1;
  const [it, its] = many ? ["them", "their codes"] : ["it", "its code"];
  const which = many ? `You have orders as a guest: ${codes.join(", ")}.` : `You have an order as a guest: ${codes[0]}.`;
  return (
    <p role="status" className="break-words rounded-md bg-accent-soft p-3 text-sm">
      {saving ? (
        <>{which} A new account keeps {it}. If you sign in to an account you already have, you won&apos;t see {it} or {its} there.</>
      ) : (
        <>
          {codes.length > 0
            ? <>{which} If you sign in to another account, you won&apos;t see {it} or {its} there.</>
            : <>If you have an order as a guest, you won&apos;t see it or its code in another account.</>}{" "}
          <Link href="/account" className="font-bold text-primary underline">Save your account</Link> instead to keep {it}.
        </>
      )}
    </p>
  );
}
