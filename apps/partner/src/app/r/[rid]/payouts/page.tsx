"use client";

import { formatNaira, formatPeriod, type Settlement } from "@gudmeal/api-client";
import { Badge, DataTable, ErrorState, Skeleton } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { use } from "react";
import { useApi } from "@/lib/api";

/** There can be nothing to pay: the shop has had its share already, or it owes something back. */
const outcome = (s: Settlement) => (s.net_kobo <= 0 ? <Badge>Nothing to pay out</Badge>
  : s.status === "paid" ? <Badge tone="success">Paid</Badge> : <Badge tone="warning">Not paid yet</Badge>);

/** The columns that a shop looks for stand first, close together on a phone: all three are in view there. */
const CLOSE = "max-sm:px-2!";

export default function PayoutsPage({ params }: { params: Promise<{ rid: string }> }) {
  const { rid } = use(params);
  const api = useApi();
  const s = useQuery({ queryKey: ["settlements", rid], queryFn: () => api.partner.settlements(rid) });
  return (
    <div className="space-y-4">
      <h2 className="font-display text-2xl">Payouts</h2>
      <p className="max-w-2xl text-sm text-muted">
        What we pay you: your sales, less our commission. &quot;Sales&quot; also has what we pay you for orders that you prepared but that were then
        cancelled or not delivered. &quot;Other changes&quot; takes off what Paystack sends straight to your bank account when customers pay, and
        refunds that you pay for.
      </p>
      {s.isLoading ? <Skeleton className="h-48" /> : !s.data ? (
        <ErrorState message={s.error?.message ?? "Unavailable"} onRetry={() => s.refetch()} />
      ) : (
        <DataTable rows={s.data} rowKey={(r) => r.id} empty="No payouts yet" columns={[
          { key: "period", header: "Period", className: CLOSE, render: (r) => formatPeriod(r.period_start, r.period_end) },
          { key: "net", header: "Payout", className: CLOSE, render: (r) => <strong>{formatNaira(r.net_kobo)}</strong> },
          { key: "status", header: "Status", className: CLOSE, render: outcome },
          { key: "orders", header: "Orders", render: (r) => r.orders_count },
          { key: "gross", header: "Sales", render: (r) => formatNaira(r.gross_kobo) },
          { key: "commission", header: "Commission", render: (r) => formatNaira(r.commission_kobo) },
          { key: "adj", header: "Other changes", render: (r) => formatNaira(r.adjustments_kobo) },
        ]} />
      )}
    </div>
  );
}
