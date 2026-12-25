"use client";

import { formatDateTime, formatNaira, type Refund } from "@gudmeal/api-client";
import { Badge, Button, DataTable, ErrorState, Select, Skeleton } from "@gudmeal/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { useApi } from "@/lib/api";

const HOUR = 3_600_000;

/** What the team reads under the reason: the note of who decided or the provider, or what the refund waits for. */
const noteOf = (r: Refund) => (r.status === "needs_attention" ? "Paystack needs the customer's bank details to send this refund" : r.decision_note);

export default function RefundsPage() {
  return <Suspense><Refunds /></Suspense>;
}

function Refunds() {
  const api = useApi();
  const qc = useQueryClient();
  const router = useRouter();
  const status = useSearchParams().get("status") ?? "requested";
  const list = useQuery({ queryKey: ["refunds", status], queryFn: () => api.admin.refunds(status || undefined) });
  const done = { onSuccess: () => qc.invalidateQueries({ queryKey: ["refunds"] }) };
  const decide = useMutation({
    mutationFn: ({ id, approve, note }: { id: string; approve: boolean; note?: string }) => api.admin.decideRefund(id, approve, note), ...done,
  });
  const retry = useMutation({ mutationFn: (id: string) => api.admin.retryRefund(id), ...done });
  const outcome = useMutation({
    mutationFn: ({ id, made, note }: { id: string; made: boolean; note: string }) => api.admin.refundOutcome(id, made, note), ...done,
  });
  const error = (decide.error ?? retry.error ?? outcome.error) as Error | null;
  /** Asks for the note first. Cancel (or Esc) stops here: nothing is approved, rejected or paid. */
  const ask = (id: string, approve: boolean) => {
    const note = window.prompt(`${approve ? "Approve" : "Reject"} this refund? Note for the audit log (you can leave it empty). Cancel changes nothing.`);
    if (note === null) return;
    decide.mutate({ id, approve, note: note.trim() || undefined });
  };
  /** The provider never said how this refund ended: a person looks, and says what they found. */
  const settle = (id: string, made: boolean) => {
    const note = window.prompt(made
      ? "The payment provider's dashboard shows this refund as made? Say what you found. The order is then marked refunded."
      : "The payment provider's dashboard shows that this refund was NOT made? Say what you found. It can then be sent again, so if it is made after all the customer is refunded twice.")?.trim();
    if (note) outcome.mutate({ id, made, note });
  };
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="font-display text-3xl">Refunds</h1>
        <Select value={status} onChange={(e) => router.replace(`/refunds?status=${e.target.value}`)} className="w-44" aria-label="Status">
          {["requested", "approved", "processing", "needs_attention", "succeeded", "failed", "rejected", ""].map((s) => (
            <option key={s} value={s}>{s.replaceAll("_", " ") || "All"}</option>
          ))}
        </Select>
      </div>
      <p className="text-sm text-muted">
        Approving a refund requires the finance role; it is executed through the payment provider and posted to the ledger. A failed refund waits here
        until finance tries again. One that needs attention waits until Paystack has the customer&apos;s bank details. One still processing after an hour
        is asked about every few minutes; if it stays, look it up at the payment provider.
      </p>
      {error && <ErrorState message={error.message} />}
      {list.isLoading ? <Skeleton className="h-64" /> : list.error ? <ErrorState message={(list.error as Error).message} /> : (
        <DataTable rows={list.data ?? []} rowKey={(r) => r.id} empty="No refunds" columns={[
          { key: "when", header: "Requested", render: (r) => formatDateTime(r.created_at) },
          { key: "order", header: "Order", render: (r) => r.order_id ? <Link className="text-primary" href={`/orders/${r.order_id}`}>{r.order_id.slice(0, 8)}</Link> : "None" },
          { key: "amount", header: "Amount", render: (r) => <strong>{formatNaira(r.amount_kobo)}</strong> },
          { key: "reason", header: "Reason", render: (r) => (
            <div className="max-w-xs">
              <span className="line-clamp-2">{r.reason}</span>
              {noteOf(r) && <span className="line-clamp-3 text-xs text-muted">{noteOf(r)}</span>}
            </div>
          ) },
          { key: "liability", header: "Liability", render: (r) => r.liability },
          { key: "status", header: "Status", render: (r) => <Badge tone={r.status === "succeeded" ? "success" : r.status === "requested" ? "warning" : r.status === "failed" || r.status === "needs_attention" ? "danger" : "neutral"}>{r.status.replaceAll("_", " ")}</Badge> },
          { key: "actions", header: "", render: (r) => r.status === "requested" ? (
            <div className="flex gap-2">
              <Button size="sm" onClick={() => ask(r.id, true)}>Approve</Button>
              <Button size="sm" variant="outline" onClick={() => ask(r.id, false)}>Reject</Button>
            </div>
          ) : r.status === "failed" ? (
            <Button size="sm" loading={retry.isPending && retry.variables === r.id}
              onClick={() => { if (window.confirm(`Send the refund of ${formatNaira(r.amount_kobo)} to the payment provider again?`)) retry.mutate(r.id); }}>Try again</Button>
          ) : r.status === "needs_attention" || (r.status === "processing" && Date.now() - Date.parse(r.decided_at ?? r.created_at) > HOUR) ? (
            <div className="flex gap-2">
              <Button size="sm" variant="outline" onClick={() => settle(r.id, true)}>Was made</Button>
              <Button size="sm" variant="outline" onClick={() => settle(r.id, false)}>Was not made</Button>
            </div>
          ) : null },
        ]} />
      )}
    </div>
  );
}
