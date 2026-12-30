"use client";

import { formatWhen, type AdminOrder, type Refund } from "@gudmeal/api-client";
import { Badge, Card } from "@gudmeal/ui";
import Link from "next/link";
import { RefundList } from "@/components/refund-list";
import { useCan } from "@/lib/can";
import { STATUS_TONE, numberOf } from "@/lib/tickets";

/** What people wrote to us about the order, those that are still open first: before somebody pays back the same thing twice. */
export function RequestsCard({ requests }: { requests: NonNullable<AdminOrder["requests"]> }) {
  const can = useCan();
  const over = (status: string) => Number(status === "resolved" || status === "closed");
  return (
    <Card className="space-y-2 p-5 text-sm">
      <h2 className="font-semibold">Requests about this order</h2>
      <ul className="divide-y divide-border">
        {[...requests].sort((a, b) => over(a.status) - over(b.status)).map((r) => {
          const name = `${r.category_label} ${numberOf(r)}`;
          return (
            <li key={r.id} className="flex flex-wrap items-center gap-x-2 gap-y-1 break-words py-2 first:pt-0 last:pb-0">
              {can("support:manage") ? <Link href={`/support/${r.id}`} className="inline-flex min-h-11 min-w-0 items-center font-semibold text-primary-strong">{name}</Link> : <strong>{name}</strong>}
              <Badge tone={STATUS_TONE[r.status]}>{r.status_label}</Badge>
              <span className="text-xs text-muted">{formatWhen(r.created_at)}</span>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}

/** The money that went back for an order, or that somebody asked for. */
export function RefundsCard({ refunds }: { refunds: Refund[] }) {
  const can = useCan();
  return (
    <Card className="space-y-3 p-5 text-sm">
      <h2 className="font-semibold">Refunds</h2>
      <RefundList refunds={refunds} />
      {can("refunds:approve") && <Link href="/refunds" className="inline-flex min-h-11 items-center font-semibold text-primary-strong">Open the Refunds page</Link>}
    </Card>
  );
}
