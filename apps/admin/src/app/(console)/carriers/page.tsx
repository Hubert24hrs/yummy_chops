"use client";

import { formatNaira, idempotentCalls, nairaToKobo, type CarrierBalances } from "@gudmeal/api-client";
import { Button, Card, DataTable, ErrorState, Field, Input, Skeleton } from "@gudmeal/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { InView } from "@/components/in-view";
import { TransferDialog } from "@/components/transfer-dialog";
import { TryingAgain } from "@/components/trying-again";
import { useApi } from "@/lib/api";
import { READ_ONCE } from "@/lib/asking";
import { useStep } from "@/lib/step";

type Carrier = CarrierBalances["carriers"][number];

/** What the transport companies that carry waybills between cities are owed, and recording a payout to one of them. */
export default function CarriersPage() {
  const api = useApi();
  const qc = useQueryClient();
  const balances = useQuery({ queryKey: ["carrier-balances"], queryFn: () => api.admin.carrierBalances(), ...READ_ONCE });
  const readAgain = () => qc.invalidateQueries({ queryKey: ["carrier-balances"] });
  const [to, setTo] = useState<Carrier | null>(null);
  // A payout keeps its key only until the API answers it. The same payout sent again after a network error is
  // recorded once; a corrected one, or one sent again after a refusal, is a new request.
  const [sendPayout] = useState(() => idempotentCalls("carrier"));
  // After a "no" the page is read again too: a colleague may have recorded this transfer already.
  const pay = useStep(
    ({ id, amount, ref }: { id: string; amount: number; ref: string }) => sendPayout({ id, amount, ref }, (key) => api.admin.carrierPayout(id, amount, ref, key)),
    async () => { await readAgain(); setTo(null); }, readAgain,
  );

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-display text-3xl">Carrier payouts</h1>
        <p className="text-sm text-muted">
          What we owe the transport companies that carry interstate waybills. Pay them by bank transfer, then record the payout here.
        </p>
      </div>
      {!to && pay.error && <InView><ErrorState message={pay.error.message} /></InView>}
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
            { key: "a", header: "", pinned: true, render: (c) => (
              <Button size="sm" className="min-h-11" loading={pay.busy && pay.input?.id === c.carrier_id} disabled={pay.busy} aria-label={`Record payout: ${c.name}`}
                onClick={() => { pay.clear(); setTo(c); }}>Record payout</Button>
            ) },
          ]} />
        </Card>
      )}
      {to && <Payout to={to} step={pay} onSend={(amount, ref) => pay.run({ id: to.carrier_id, amount, ref })} onClose={() => setTo(null)} />}
    </div>
  );
}

/** How much was sent to one of them, and the reference of the transfer. */
function Payout({ to, step, onSend, onClose }: {
  to: Carrier; step: { busy: boolean; error: Error | null }; onSend: (kobo: number, reference: string) => void; onClose: () => void;
}) {
  const [naira, setNaira] = useState(String(to.owed_kobo / 100));
  const kobo = nairaToKobo(Number(naira));
  return (
    <TransferDialog title={`What did you pay ${to.name}?`} action="Record payout" ready={kobo > 0} step={step} onSend={(reference) => onSend(kobo, reference)} onClose={onClose}>
      <Field label="Amount paid (₦)" htmlFor="payout-amount" error={kobo > 0 ? undefined : "Enter an amount"} hint={`We owe them ${formatNaira(to.owed_kobo)}. This does not send any money.`}>
        <Input id="payout-amount" type="number" inputMode="decimal" min={0} step="any" value={naira} onChange={(e) => setNaira(e.target.value)} />
      </Field>
    </TransferDialog>
  );
}
