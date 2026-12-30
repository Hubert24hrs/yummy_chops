"use client";

import { formatNaira, formatWhen, type Refund } from "@gudmeal/api-client";
import { Badge } from "@gudmeal/ui";
import { useMe } from "@/lib/can";
import { REFUND_STATUS, byWhom, namesOf } from "@/lib/refunds";

/** The refunds of one order, on its page and on those of the requests about it. What can be done about them is on the Refunds page. */
export function RefundList({ refunds }: { refunds: Refund[] }) {
  const me = useMe().data?.uid;
  return (
    <ul className="divide-y divide-border">
      {refunds.map((r) => (
        <li key={r.id} className="space-y-1 break-words py-3 first:pt-0 last:pb-0">
          <p className="flex flex-wrap items-center gap-2">
            <strong className="tabular-nums">{formatNaira(r.amount_kobo)}</strong>
            <Badge tone={REFUND_STATUS[r.status]?.tone}>{REFUND_STATUS[r.status]?.label ?? r.status.replaceAll("_", " ")}</Badge>
            {r.status === "succeeded" && r.completed_at && <span className="text-xs text-muted">{formatWhen(r.completed_at)}</span>}
          </p>
          {r.status === "called_off" && r.provider_note && <p className="text-xs first-letter:uppercase">{r.provider_note}</p>}
          <p>{r.reason_label ?? r.reason}{namesOf(r.things) && `: ${namesOf(r.things)}`}</p>
          <p className="text-xs text-muted">Asked for by {byWhom(r.requested_by, r.requested_by_name, me)}, {formatWhen(r.created_at)}</p>
          {r.decided_by && <p className="text-xs text-muted">Decided by {byWhom(r.decided_by, r.decided_by_name, me)}{r.decided_at && `, ${formatWhen(r.decided_at)}`}</p>}
          {r.decision_note && <p className="whitespace-pre-line text-xs text-muted">Our note: {r.decision_note}</p>}
        </li>
      ))}
    </ul>
  );
}
