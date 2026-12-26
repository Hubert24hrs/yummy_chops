"use client";

import { formatDateTime, formatNaira, type PaymentView } from "@gudmeal/api-client";
import { Badge, Button, DataTable, ErrorState, Field, Select, Skeleton, Textarea } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Dialog, DialogButtons, LONG_LABEL, Refused } from "@/components/dialog";
import { TryingAgain } from "@/components/trying-again";
import { useApi } from "@/lib/api";
import { SAYS_SO } from "@/lib/asking";
import { useCan } from "@/lib/can";
import { PAYMENT_STATUS } from "@/lib/payments";
import { useReadAgain, useStep } from "@/lib/step";

/** What a payment without an order of its own was for. */
const PURPOSE: Record<string, string> = { plus: "Yummy Chops Plus", basket: "Several orders", group_share: "Group order share" };
const CHANNEL: Record<string, string> = { ussd: "USSD" };
/** Why a payment was flagged. Why one failed is said in the payment provider's own words. */
const WRONG: Record<string, string> = {
  amount_mismatch: "Another amount arrived than was asked for", currency_mismatch: "It came in another currency",
  reference_mismatch: "It came with another reference", unknown_purpose: "We don't know what it was for",
};
const inWords = (key: string) => key.replaceAll("_", " ");
function whyNot({ failure_reason: reason, status }: PaymentView): string[] {
  if (!reason || reason === status) return [];
  const parts = reason.split(",");
  return parts.every((part) => part in WRONG) ? parts.map((part) => WRONG[part]!) : [inWords(reason)];
}

/** "₦17,670 arrived", when it is not what was asked for. Money in another currency has no amount in naira. */
const arrived = ({ received_kobo: received, amount_kobo, failure_reason }: PaymentView): string | undefined =>
  received != null && received !== amount_kobo && !failure_reason?.includes("currency_mismatch") ? `${formatNaira(received)} arrived` : undefined;

type Decision = "accept" | "refund";
const DECISIONS: [action: Decision, label: string][] = [["accept", "Take it as paid"], ["refund", "Give it back"]];
/** What came of a decision. When somebody gave a payment back on the provider's own pages before, nothing is sent: it ends as one that failed. */
const cameOf = ({ reference, status, failure_reason }: PaymentView, action?: Decision) =>
  status === "failed" ? `Payment ${reference}: ${failure_reason ?? "It went back already"}. Nothing was sent again.`
    : action === "refund" ? `Everything that arrived for payment ${reference} goes back to whoever paid it.` : `Payment ${reference} counts as paid.`;

export default function PaymentsPage() {
  return <Suspense><Payments /></Suspense>;
}

function Payments() {
  const api = useApi();
  const can = useCan();
  const router = useRouter();
  const readAgain = useReadAgain();
  const status = useSearchParams().get("status") ?? "";
  const list = useQuery({
    queryKey: ["payments", status],
    queryFn: async () => {
      if (status) return api.admin.payments(status);
      // The server gives the newest ones only: an older one that somebody still has to decide about is asked for by itself.
      const [flagged, all] = await Promise.all([api.admin.payments("flagged"), api.admin.payments()]);
      return [...flagged, ...all.filter((p) => !flagged.some((f) => f.id === p.id))];
    },
    refetchInterval: 20_000, ...SAYS_SO,
  });
  const [about, setAbout] = useState<{ payment: PaymentView; action: Decision } | null>(null);
  const [open, setOpen] = useState(false);
  const [now, setNow] = useState<PaymentView | null>(null); // as it is after the decision
  const step = useStep(
    (note: string) => api.admin.resolvePayment(about!.payment.id, about!.action, note),
    async (payment) => { setNow(payment); await readAgain(); setOpen(false); },
    () => void readAgain(), // perhaps somebody else has decided meanwhile
  );
  const start = (payment: PaymentView, action: Decision) => { step.clear(); setNow(null); setAbout({ payment, action }); setOpen(true); };

  return (
    <div tabIndex={-1} className="space-y-4 outline-none">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="font-display text-3xl">Payments</h1>
        <div className="w-48">
          <Select value={status} onChange={(e) => router.replace(e.target.value ? `/payments?status=${e.target.value}` : "/payments")} aria-label="Status">
            <option value="">All</option>
            {Object.entries(PAYMENT_STATUS).map(([key, { label }]) => <option key={key} value={key}>{label}</option>)}
          </Select>
        </div>
      </div>
      <p className="text-sm text-muted">
        A payment is flagged when the payment provider has the money, but it is not what we asked for. Its order waits until somebody who looks after the money decides about it.
      </p>
      <p role="status" className="text-sm font-semibold">{now && !open && cameOf(now, about?.action)}</p>
      {!open && about && step.error && <ErrorState message={`Payment ${about.payment.reference}: ${step.error.message}`} />}
      {list.isError && list.data && <TryingAgain what="This list" />}
      {!list.data ? (
        list.isFetching ? <Skeleton className="h-64" /> : <ErrorState message={list.error?.message ?? "Unavailable"} onRetry={() => list.refetch()} />
      ) : (
        <DataTable rows={list.data} rowKey={(p) => p.id} empty="No payments" columns={[
          { key: "when", header: "Created", render: (p) => (
            <div className="space-y-1">
              <p className="whitespace-nowrap">{formatDateTime(p.created_at)}</p>
              {p.order_id
                ? <Link className="inline-flex min-h-11 items-center text-primary" href={`/orders/${p.order_id}`}>Order {p.order_id.slice(0, 8)}</Link>
                : <p className="text-muted">{PURPOSE[p.purpose ?? ""] ?? "No order"}</p>}
            </div>
          ) },
          { key: "how", header: "How", render: (p) => (
            <div className="space-y-1">
              <p className="first-letter:uppercase">{inWords(p.provider)}{p.channel && `, ${CHANNEL[p.channel] ?? inWords(p.channel)}`}</p>
              <p className="font-mono text-xs">{p.reference}</p>
            </div>
          ) },
          { key: "amount", header: "Amount", render: (p) => (
            <div className="space-y-1">
              <strong>{formatNaira(p.amount_kobo)}</strong>
              {arrived(p) && <p className="text-sm font-semibold text-danger">{arrived(p)}</p>}
            </div>
          ) },
          { key: "refunded", header: "Refunded", render: (p) => (p.refunded_kobo ? formatNaira(p.refunded_kobo) : "—") },
          { key: "status", header: "Status", render: (p) => (
            <div className="max-w-xs space-y-1 break-words">
              <Badge tone={PAYMENT_STATUS[p.status]?.tone}>{PAYMENT_STATUS[p.status]?.label ?? inWords(p.status)}</Badge>
              {whyNot(p).map((why) => <p key={why} className="text-xs first-letter:uppercase">{why}</p>)}
            </div>
          ) },
          ...(can("refunds:approve") && list.data.some((p) => p.status === "flagged") ? [{ key: "actions", header: "What to do", render: (p: PaymentView) => p.status === "flagged" && (
            <div className="flex min-w-36 flex-col items-start gap-2">
              {DECISIONS.map(([action, label]) => (
                <Button key={action} size="sm" variant="outline" className="min-h-11" disabled={step.busy} onClick={() => start(p, action)}>{label}</Button>
              ))}
            </div>
          ) }] : []),
        ]} />
      )}
      {open && about && <Decide {...about} step={step} onClose={() => setOpen(false)} />}
    </div>
  );
}

/** A payment that is not what we asked for: it counts all the same, or what arrived goes back. */
function Decide({ payment: p, action, step, onClose }: {
  payment: PaymentView; action: Decision; step: { run: (note: string) => void; busy: boolean; error: Error | null }; onClose: () => void;
}) {
  const [note, setNote] = useState("");
  const back = action === "refund";
  return (
    <Dialog title={back ? "Give this payment back?" : "Take this payment as paid?"} onClose={onClose} footer={
      <DialogButtons onClose={onClose}>
        <Button variant={back ? "danger" : "primary"} className={LONG_LABEL} loading={step.busy} disabled={note.trim().length < 5} onClick={() => step.run(note.trim())}>
          {back ? "Give it back" : "Take it as paid"}
        </Button>
      </DialogButtons>
    }>
      <div className="space-y-4">
        <div className="space-y-1 break-words rounded-md bg-surface-muted p-3 text-sm">
          <p>Payment {p.reference}: <strong>{formatNaira(p.amount_kobo)}</strong> was to be paid.</p>
          {arrived(p) && <p className="font-semibold">{arrived(p)}.</p>}
          {whyNot(p).map((why) => <p key={why}>{why}.</p>)}
        </div>
        <p className="text-sm">
          {back
            ? "Everything that arrived goes back to whoever paid it, at once. They can pay again."
            : "We ask the payment provider how much arrived. When it is exactly what was to be paid, the payment counts and the order goes on."}
        </p>
        <Field label="What did you find out?" htmlFor="payment-note" hint="At least 5 characters. Only our team reads it.">
          <Textarea id="payment-note" value={note} maxLength={500} disabled={step.busy} onChange={(e) => setNote(e.target.value)} />
        </Field>
        <Refused error={step.error} />
      </div>
    </Dialog>
  );
}
