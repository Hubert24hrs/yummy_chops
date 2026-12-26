"use client";

import { formatNaira, formatWhen, type Refund } from "@gudmeal/api-client";
import { Badge, Card } from "@gudmeal/ui";
import Link from "next/link";
import { useCan, useMe } from "@/lib/can";
import { REFUND_STATUS, byWhom } from "@/lib/refunds";

/** The money that went back for an order, or that somebody asked for. What can be done about it is on the Refunds page. */
export function RefundsCard({ refunds }: { refunds: Refund[] }) {
  const can = useCan();
  const me = useMe().data?.uid;
  return (
    <Card className="space-y-3 p-5 text-sm">
      <h2 className="font-semibold">Refunds</h2>
      <ul className="divide-y divide-border">
        {refunds.map((r) => (
          <li key={r.id} className="space-y-1 break-words py-3 first:pt-0 last:pb-0">
            <p className="flex flex-wrap items-center gap-2">
              <strong className="tabular-nums">{formatNaira(r.amount_kobo)}</strong>
              <Badge tone={REFUND_STATUS[r.status]?.tone}>{REFUND_STATUS[r.status]?.label ?? r.status.replaceAll("_", " ")}</Badge>
              {r.status === "succeeded" && r.completed_at && <span className="text-xs text-muted">{formatWhen(r.completed_at)}</span>}
            </p>
            {r.status === "called_off" && r.provider_note && <p className="text-xs first-letter:uppercase">{r.provider_note}</p>}
            <p>{r.reason_label ?? r.reason}</p>
            <p className="text-xs text-muted">Asked for by {byWhom(r.requested_by, r.requested_by_name, me)}, {formatWhen(r.created_at)}</p>
            {r.decided_by && <p className="text-xs text-muted">Decided by {byWhom(r.decided_by, r.decided_by_name, me)}{r.decided_at && `, ${formatWhen(r.decided_at)}`}</p>}
          </li>
        ))}
      </ul>
      {can("refunds:approve") && <Link href="/refunds" className="inline-flex min-h-11 items-center font-semibold text-primary-strong">Open the Refunds page</Link>}
    </Card>
  );
}
