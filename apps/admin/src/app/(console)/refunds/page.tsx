"use client";

import { formatDateTime, formatNaira, type Refund } from "@gudmeal/api-client";
import { Badge, Button, DataTable, ErrorState, Select, Skeleton } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { TryingAgain } from "@/components/trying-again";
import { useApi } from "@/lib/api";
import { SAYS_SO } from "@/lib/asking";
import { useCan, useMe } from "@/lib/can";
import { alsoBack, BEARER, byWhom, inParts, namesOf, paidAllTheSame, REFUND_STATUS } from "@/lib/refunds";
import { useReadAgain, useStep } from "@/lib/step";
import { orderName } from "@/lib/words";
import { RefundJobDialog, type RefundJob } from "./dialogs";

/** What somebody may have to do something about: first what waits for us. The server gives one status at a time. */
const OPEN = ["requested", "needs_attention", "failed", "approved", "processing"];
/** What can be done about a refund now; the server has the last word. */
const JOBS: Record<string, [job: RefundJob, label: string][]> = {
  requested: [["approve", "Approve"], ["reject", "Don't approve"]],
  failed: [["again", "Try again"], ["look_up", "It was made already"]],
  processing: [["look_up", "Look it up"]],
  needs_attention: [["bank", "Enter bank details"], ["look_up", "Look it up"]],
};

/** Which things it is about. An older server only says how many. */
function aboutThings({ things, lines = [] }: Refund): string {
  if (things) return namesOf(things);
  const n = lines.reduce((sum, l) => sum + l.quantity, 0);
  return n ? `About ${n === 1 ? "1 thing" : `${n} things`} of the order` : "";
}
const same = (a: string, b: string | null | undefined) => a.trim().toLowerCase() === b?.trim().toLowerCase();
/** What the payment provider said. That it needs bank details stays on the record when somebody has given them. */
const providerNote = ({ provider_note: note, status }: Refund) => (note && status !== "needs_attention" && /bank details/i.test(note) ? null : note);

export default function RefundsPage() {
  return <Suspense><Refunds /></Suspense>;
}

function Refunds() {
  const api = useApi();
  const can = useCan();
  const me = useMe();
  const router = useRouter();
  const readAgain = useReadAgain();
  const status = useSearchParams().get("status") ?? "open";
  const list = useQuery({
    queryKey: ["refunds", status],
    queryFn: async () => (status === "open" ? (await Promise.all(OPEN.map((s) => api.admin.refunds(s)))).flat() : api.admin.refunds(status || undefined)),
    refetchInterval: 30_000, ...SAYS_SO,
  });
  const [about, setAbout] = useState<Refund | null>(null);
  const [job, setJob] = useState<RefundJob | null>(null);
  const [now, setNow] = useState<Refund | null>(null); // as it is after what was done
  const step = useStep(
    (send: () => Promise<Refund | null>) => send(),
    async (refund) => {
      if (!refund) return;
      setNow(refund);
      await readAgain();
      setJob(null);
    },
    () => void readAgain(), // the server may have learnt how it is before it said no
  );
  const start = (refund: Refund, what: RefundJob) => { step.clear(); setNow(null); setAbout(refund); setJob(what); };
  const who = (uid: string | null | undefined, name: string | null | undefined) => byWhom(uid, name, me.data?.uid);

  return (
    <div tabIndex={-1} className="space-y-4 outline-none">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="font-display text-3xl">Refunds</h1>
        <div className="w-60 max-w-full">
          <Select value={status} onChange={(e) => router.replace(`/refunds?status=${e.target.value}`)} aria-label="Status">
            <option value="open">Not finished yet</option>
            {Object.entries(REFUND_STATUS).map(([key, { label }]) => <option key={key} value={key}>{label.split(":")[0]}</option>)}
            <option value="">All</option>
          </Select>
        </div>
      </div>
      <p className="text-sm text-muted">
        What our team asks for waits here until somebody who looks after the money agrees. The payment provider then sends it back to where the payment came from.
      </p>
      <p role="status" className="text-sm font-semibold">
        {now && !job && `The refund of ${formatNaira(now.amount_kobo)} ${REFUND_STATUS[now.status]?.it ?? `is now: ${now.status.replaceAll("_", " ")}`}.`}
      </p>
      {!job && about && step.error && <ErrorState message={`The refund of ${formatNaira(about.amount_kobo)}: ${step.error.message}`} />}
      {list.isError && list.data && <TryingAgain what="This list" />}
      {!list.data ? (
        list.isFetching ? <Skeleton className="h-64" /> : <ErrorState message={list.error?.message ?? "Unavailable"} onRetry={() => list.refetch()} />
      ) : (
        <DataTable rows={list.data} rowKey={(r) => r.id} empty={status === "open" ? "No refund waits for anybody" : "No refunds"} columns={[
          { key: "when", header: "Asked for", render: (r) => (
            <div className="space-y-1">
              <p className="whitespace-nowrap">{formatDateTime(r.created_at)}</p>
              {r.order_id
                ? <Link className="inline-flex min-h-11 items-center text-primary" href={`/orders/${r.order_id}`}>{orderName(r.order_code, r.order_id)}</Link>
                : <p className="text-muted">No order</p>}
            </div>
          ) },
          { key: "amount", header: "Amount", render: (r) => (
            <div className="max-w-52 space-y-1">
              <strong>{formatNaira(r.amount_kobo)}</strong>
              {inParts(r.parts) && <p className="text-xs text-muted">{inParts(r.parts)}</p>}
              <p className="text-xs">{BEARER[r.liability] ?? r.liability} bears it</p>
              {paidAllTheSame(r).map((line) => <p key={line} className="text-xs">{line}</p>)}
            </div>
          ) },
          { key: "why", header: "Why", render: (r) => (
            <div className="max-w-xs space-y-1 break-words">
              {r.reason_label && <p className="font-semibold">{r.reason_label}</p>}
              {!same(r.reason, r.reason_label) && <p className={r.reason_label ? "text-xs text-muted" : undefined}>{r.reason}</p>}
              {aboutThings(r) && <p>{aboutThings(r)}</p>}
              {alsoBack(r) && <p className="rounded-md bg-accent-soft p-2 text-xs font-semibold">{alsoBack(r)}</p>}
            </div>
          ) },
          { key: "who", header: "Who", render: (r) => (
            <div className="max-w-xs space-y-1 break-words">
              {r.requested_by && <p>Asked for by {who(r.requested_by, r.requested_by_name)}</p>}
              {r.decided_by && <p>Decided by {who(r.decided_by, r.decided_by_name)}{r.decided_at && <span className="text-xs text-muted">, {formatDateTime(r.decided_at)}</span>}</p>}
              {r.decision_note && <p className="whitespace-pre-line text-xs text-muted">Our note: {r.decision_note}</p>}
            </div>
          ) },
          { key: "status", header: "Status", render: (r) => (
            <div className="max-w-xs space-y-1 break-words">
              <Badge tone={REFUND_STATUS[r.status]?.tone}>{REFUND_STATUS[r.status]?.label ?? r.status.replaceAll("_", " ")}</Badge>
              {r.status === "succeeded" && r.completed_at && <p className="text-xs text-muted">{formatDateTime(r.completed_at)}</p>}
              {providerNote(r) && <p className="text-xs first-letter:uppercase">{providerNote(r)}</p>}
              {(r.sent_at || r.sent_to) && <p className="text-xs">Sent{r.sent_to && ` to ${r.sent_to}`}{r.sent_at && ` on ${formatDateTime(r.sent_at)}`}</p>}
              {r.provider_refund_id && <p className="text-xs text-muted">Its number at the payment provider: {r.provider_refund_id}</p>}
            </div>
          ) },
          ...(can("refunds:approve") ? [{ key: "actions", header: "What to do", pinned: true, render: (r: Refund) => (
            <div className="flex flex-col items-start gap-2">
              {JOBS[r.status]?.map(([what, label]) => (
                <Button key={what} size="sm" variant={what === "approve" ? "primary" : "outline"} className="min-h-11" disabled={step.busy} onClick={() => start(r, what)}>{label}</Button>
              ))}
            </div>
          ) }] : []),
        ]} />
      )}
      {job && about && <RefundJobDialog key={`${about.id} ${job}`} job={job} refund={about} step={step} onClose={() => setJob(null)} />}
    </div>
  );
}
