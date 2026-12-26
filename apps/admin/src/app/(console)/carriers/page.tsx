"use client";

import { formatNaira, idempotentCalls } from "@gudmeal/api-client";
import { Button, Card, DataTable, ErrorState, Skeleton } from "@gudmeal/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { InView } from "@/components/in-view";
import { TryingAgain } from "@/components/trying-again";
import { useApi } from "@/lib/api";
import { READ_ONCE } from "@/lib/asking";
import { useStep } from "@/lib/step";

/** What the transport companies that carry waybills between cities are owed, and recording a payout to one of them. */
export default function CarriersPage() {
  const api = useApi();
  const qc = useQueryClient();
  const balances = useQuery({ queryKey: ["carrier-balances"], queryFn: () => api.admin.carrierBalances(), ...READ_ONCE });
  const readAgain = () => qc.invalidateQueries({ queryKey: ["carrier-balances"] });
  // A payout keeps its key only until the API answers it. The same payout sent again after a network error is
  // recorded once; a corrected one, or one sent again after a refusal, is a new request.
  const [sendPayout] = useState(() => idempotentCalls("carrier"));
  // After a "no" the page is read again too: a colleague may have recorded this transfer already.
  const pay = useStep(async ({ id, amount, ref }: { id: string; amount: number; ref: string }) => {
    if (!amount || ref.length < 4) throw new Error("Enter the amount and the bank reference");
    return sendPayout({ id, amount, ref }, (key) => api.admin.carrierPayout(id, amount, ref, key));
  }, readAgain, readAgain);
  /** Asks for the amount and the bank reference. Cancel on either stops here: nothing is recorded. */
  const askPayout = (id: string, owed: number) => {
    const naira = window.prompt("Amount paid (₦)", String(owed / 100));
    if (naira === null) return;
    const ref = window.prompt("Bank transfer reference");
    if (ref === null) return;
    pay.run({ id, amount: Math.round(Number(naira.replace(/[^0-9.]/g, "")) * 100), ref: ref.trim() });
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-display text-3xl">Carrier payouts</h1>
        <p className="text-sm text-muted">
          What we owe the transport companies that carry interstate waybills. Pay them by bank transfer, then record the payout here.
        </p>
      </div>
      {pay.error && <InView><ErrorState message={pay.error.message} /></InView>}
      {balances.isError && balances.data && <TryingAgain what="This list" />}
      {!balances.data ? (
        balances.isFetching ? <Skeleton className="h-48" /> : <ErrorState message={balances.error?.message ?? "Unavailable"} onRetry={() => balances.refetch()} />
      ) : (
        <Card className="space-y-4 p-5">
          <div className="flex flex-wrap items-baseline justify-between gap-3">
            <h2 className="font-semibold">Owed to carriers</h2>
            <p className="text-sm text-muted">In total <strong className="text-text">{formatNaira(balances.data.total_owed_kobo)}</strong></p>
          </div>
          <DataTable rows={balances.data.carriers} rowKey={(c) => c.carrier_id} empty="Nothing owed to carriers" columns={[
            { key: "n", header: "Carrier", render: (c) => c.name },
            { key: "o", header: "Owed", render: (c) => <strong>{formatNaira(c.owed_kobo)}</strong> },
            { key: "a", header: "", render: (c) => (
              <Button size="sm" className="min-h-11" loading={pay.busy && pay.input?.id === c.carrier_id} disabled={pay.busy} aria-label={`Record payout: ${c.name}`}
                onClick={() => askPayout(c.carrier_id, c.owed_kobo)}>Record payout</Button>
            ) },
          ]} />
        </Card>
      )}
    </div>
  );
}
