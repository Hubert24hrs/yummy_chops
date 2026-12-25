"use client";

import { ApiError, formatNaira, idempotentCalls } from "@gudmeal/api-client";
import { Button, Card, ErrorState, Skeleton } from "@gudmeal/ui";
import { useMutation, useQuery } from "@tanstack/react-query";
import { ShieldCheck } from "lucide-react";
import { useState } from "react";
import { PlusSummary } from "@/components/growth";
import { goToPaymentPage, HowToPay } from "@/components/payment-page";
import { useApi } from "@/lib/api";

const errorText = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong. Please try again.");

export function PlusView() {
  const api = useApi();
  const plus = useQuery({ queryKey: ["plus"], queryFn: () => api.plus.get() });
  // The key is kept only until the API answers: trying again after a refusal is a new request (see `idempotentCalls`).
  const [sendJoin] = useState(() => idempotentCalls("plus"));
  const join = useMutation({
    mutationFn: () => sendJoin({}, (key) => api.plus.subscribe(key)),
    onSuccess: (res) => goToPaymentPage(res.payment),
  });

  if (plus.isLoading) return <div className="container-page max-w-2xl py-8"><Skeleton className="h-80" /></div>;
  if (plus.error || !plus.data) {
    return <div className="container-page max-w-2xl py-8"><ErrorState message={errorText(plus.error)} onRetry={() => plus.refetch()} /></div>;
  }
  const { plan, member, membership } = plus.data;
  // Members can renew in the last days of their period; the new period starts when the current one ends.
  const canJoin = plan.enabled && (!member || Boolean(membership?.can_renew));

  return (
    <div className="container-page max-w-2xl space-y-5 py-8 pb-28 md:pb-12">
      <PlusSummary data={plus.data}>
        {!plan.enabled && <ErrorState message="Joining Yummy Chops Plus is paused right now." />}
        {canJoin && (
          <Card className="space-y-4 p-5">
            <h2 className="text-lg font-extrabold">{member ? "Renew early" : "Join Yummy Chops Plus"}</h2>
            <HowToPay className="text-sm" />
            <Button size="lg" block loading={join.isPending} onClick={() => join.mutate()}>
              {member ? "Renew" : "Join"} for {formatNaira(plan.price_kobo)}
            </Button>
            {join.error && <p className="text-sm font-semibold text-danger" role="alert">{errorText(join.error)}</p>}
            <p className="flex items-start gap-2 text-xs text-muted">
              <ShieldCheck className="mt-0.5 size-4 shrink-0 text-secondary" aria-hidden="true" />
              {member
                ? `Your next ${plan.period_days} days start when the current ones end.`
                : `Benefits start as soon as the payment is confirmed and last ${plan.period_days} days.`}{" "}
              We remind you once before they end, and you renew by paying again. Fees for days already paid are not refunded.
            </p>
          </Card>
        )}
      </PlusSummary>
    </div>
  );
}
