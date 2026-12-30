"use client";

import { ApiError, formatNaira, idempotentCalls, type RewardVoucher } from "@gudmeal/api-client";
import { Button, Card, ErrorState, Field, Input, Skeleton, cn } from "@gudmeal/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { RewardsSummary } from "@/components/growth";
import { LONG_LABEL } from "@/components/order-parts";
import { Sheet } from "@/components/sheet";
import { useApi } from "@/lib/api";
import { useAction } from "@/lib/order-actions";

const errorText = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong. Please try again.");

export function RewardsView() {
  const api = useApi();
  const qc = useQueryClient();
  const rewards = useQuery({ queryKey: ["rewards"], queryFn: () => api.rewards.get() });
  // The key is kept only until the API answers: other points, or trying again after a refusal, is a new request.
  const [sendRedeem] = useState(() => idempotentCalls("redeem"));
  const [code, setCode] = useState("");

  /** The points they are asked about: a voucher does not become points again. */
  const [asking, setAsking] = useState<number | null>(null);
  const redeem = useAction<{ voucher: RewardVoucher }, number>({
    mutationFn: (points) => sendRedeem({ points }, (key) => api.rewards.redeem(points, key)),
    onSuccess: () => {
      setAsking(null);
      void qc.invalidateQueries({ queryKey: ["rewards"] });
      void qc.invalidateQueries({ queryKey: ["my-vouchers"] }); // what checkout offers
    },
  });
  const apply = useMutation({
    mutationFn: () => api.rewards.applyReferral(code),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["rewards"] }),
  });

  if (rewards.isLoading) return <div className="container-page max-w-2xl py-8"><Skeleton className="h-80" /></div>;
  if (!rewards.data) {
    return <div className="container-page max-w-2xl py-8"><ErrorState message={errorText(rewards.error)} onRetry={() => rewards.refetch()} /></div>;
  }
  const data = rewards.data;
  const { step_points, step_value_kobo, min_subtotal_kobo, valid_days } = data.redeem;
  const size = cn("min-h-12", LONG_LABEL);
  return (
    <div className="container-page max-w-2xl space-y-5 py-8 pb-28 md:pb-12">
      <h1 className="sr-only">Rewards</h1>
      <RewardsSummary data={data} onRedeem={(points) => { redeem.reset(); setAsking(points); }} redeeming={redeem.isPending} answer={redeem.data && (
        <p className="rounded-md bg-secondary-soft p-3 text-sm font-semibold text-secondary" role="status">
          Your {formatNaira(redeem.data.voucher.value_kobo)} voucher {redeem.data.voucher.code} is ready. Pick it at checkout.
        </p>
      )} />
      {asking !== null && (
        <Sheet open onClose={() => setAsking(null)} title={`Turn ${asking.toLocaleString()} points into ${formatNaira((asking / step_points) * step_value_kobo)} off?`} footer={
          <>
            <Button block size="lg" className={size} loading={redeem.isPending} onClick={() => redeem.mutate(asking)}>Yes, get the voucher</Button>
            <Button variant="ghost" block size="lg" className={size} onClick={() => setAsking(null)}>Keep my points</Button>
          </>
        }>
          <div className="space-y-3 text-sm">
            <p>
              A voucher for one order{min_subtotal_kobo > 0 && ` from ${formatNaira(min_subtotal_kobo)}`}, valid {valid_days === 1 ? "1 day" : `${valid_days} days`}.
              It can&apos;t be turned back into points.
            </p>
            {redeem.error && <p className="text-danger" role="alert">{errorText(redeem.error)}</p>}
          </div>
        </Sheet>
      )}
      {data.referral.can_apply && (
        <Card className="space-y-3 p-5">
          <h2 className="text-lg font-extrabold">Got a friend&apos;s code?</h2>
          <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); if (code.trim()) apply.mutate(); }}>
            <div className="min-w-48 flex-1">
              <Field label="Referral code" htmlFor="ref-code"
                hint={data.referral.friend_gets_kobo > 0 ? `Get ${formatNaira(data.referral.friend_gets_kobo)} off your first order` : undefined}>
                <Input id="ref-code" value={code} onChange={(e) => setCode(e.target.value)} className="uppercase" autoComplete="off" />
              </Field>
            </div>
            <Button type="submit" className="min-h-11" loading={apply.isPending} disabled={!code.trim()}>Apply</Button>
          </form>
          {apply.error && <p className="text-sm text-danger" role="alert">{errorText(apply.error)}</p>}
        </Card>
      )}
      {apply.data?.voucher && (
        <p className="rounded-md bg-secondary-soft p-3 text-sm font-semibold text-secondary" role="status">
          Welcome! {formatNaira(apply.data.voucher.value_kobo)} off your first order is waiting at checkout.
        </p>
      )}
    </div>
  );
}
