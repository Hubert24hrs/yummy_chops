"use client";

import { formatDateTime, formatDayLabel, lagosDay, type MoneyCheck, type Tone } from "@gudmeal/api-client";
import { Badge, Button, Card, EmptyState, ErrorState, Field, Input, Skeleton } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { TryingAgain } from "@/components/trying-again";
import { useApi } from "@/lib/api";
import { SAYS_SO } from "@/lib/asking";
import { useCan } from "@/lib/can";
import { useReadAgain, useStep } from "@/lib/step";
import { orderName } from "@/lib/words";

/** "1 payment or refund matches", "120 payments and refunds match". */
const count = (n: number, one: string, more: string) => (n === 1 ? `1 ${one}` : `${n.toLocaleString("en-NG")} ${more}`);

/** How a check went. One that could not see everything is never called good, and one that saw nothing found nothing wrong either. */
function outcome({ checked, errors, differences, details = [] }: MoneyCheck): { label: string; tone: Tone; text: string } {
  if (details.length > 0 && details.length === differences && details.every(({ what }) => what === "not_compared")) {
    return { label: "Not compared", tone: "warning", text: checked > 0 ? "not everything could be compared" : "nothing could be compared" };
  }
  if (errors > 0) return { label: "Not finished", tone: "warning", text: "not everything could be compared" };
  if (differences > 0) return { label: "Look at it", tone: "danger", text: count(differences, "thing doesn't match", "things don't match") };
  return {
    label: "All good", tone: "success",
    text: checked > 0 ? count(checked, "payment or refund matches", "payments and refunds match") : "there was no payment and no refund to compare",
  };
}
const inWords = (run: MoneyCheck) => `${formatDayLabel(run.day)}: ${outcome(run).text}.`;

export default function ChecksPage() {
  const api = useApi();
  const can = useCan();
  const readAgain = useReadAgain();
  const list = useQuery({ queryKey: ["checks"], queryFn: () => api.admin.checks(), refetchInterval: 60_000, ...SAYS_SO });
  const yesterday = lagosDay(new Date(), -1);
  const [day, setDay] = useState(yesterday);
  const [asked, setAsked] = useState<string | null>(null); // the check whose day is compared again; null: the day of the field
  const [now, setNow] = useState<MoneyCheck | null>(null);
  const step = useStep(
    (which: string) => api.admin.runCheck(which),
    async (run) => { setNow(run); await readAgain(); }, // it may have put right a payment or a refund, and ended an alert
    () => void readAgain(), // it may have been done, although we did not hear of it
  );
  const check = (which: string, run: string | null) => { setNow(null); setAsked(run); step.run(which); };
  const mayCheck = can("refunds:approve");

  return (
    <div className="space-y-4">
      <h1 className="font-display text-3xl">Checks</h1>
      <p className="text-sm text-muted">
        Every night we compare all payments and refunds of the day before with the payment provider&apos;s own lists. What only needed an update is put right at once.
        The rest is for a person to look at.
      </p>
      {mayCheck && (
        <Card className="space-y-3 p-5">
          <div>
            <h2 className="font-semibold">Check a day again</h2>
            <p className="text-sm text-muted">For example after you put something right, or when a night was left out.</p>
          </div>
          <div className="flex flex-wrap items-end gap-3">
            <Field label="Day" htmlFor="check-day"><Input id="check-day" type="date" value={day} max={yesterday} onChange={(e) => setDay(e.target.value)} /></Field>
            <Button className="min-h-11" loading={step.busy && asked === null} disabled={!day || step.busy} onClick={() => check(day, null)}>Check again</Button>
          </div>
        </Card>
      )}
      <p role="status" className="text-sm font-semibold">{now && inWords(now)}</p>
      {step.error && <ErrorState message={step.error.message} />}
      {list.isError && list.data && <TryingAgain what="This list" />}
      {!list.data ? (
        list.isFetching ? <Skeleton className="h-64" /> : <ErrorState message={list.error?.message ?? "Unavailable"} onRetry={() => list.refetch()} />
      ) : list.data.length === 0 ? <EmptyState title="No check has run yet" /> : list.data.map((run, i) => (
        // The newest one comes first: what an older one of the same day found may be in order by now.
        <Check key={run.id} run={run} last={list.data.findIndex((r) => r.day === run.day) === i}>
          {mayCheck && (
            <Button size="sm" variant="outline" className="min-h-11" aria-label={`Check again: ${formatDayLabel(run.day)}`}
              loading={step.busy && asked === run.id} disabled={step.busy} onClick={() => check(run.day, run.id)}>Check again</Button>
          )}
        </Check>
      ))}
    </div>
  );
}

/** One comparison, and what did not match in the server's words. `children`: what can be done, only for the last one of its day. */
function Check({ run, last, children }: { run: MoneyCheck; last: boolean; children: ReactNode }) {
  const { label, tone } = outcome(run);
  const details = run.details ?? [];
  const more = run.differences - details.length;
  return (
    <article aria-label={inWords(run)}>
      <Card className="space-y-3 p-5 text-sm">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <h2 className="min-w-0 text-base font-semibold">{inWords(run)}</h2>
          {last ? <Badge tone={tone}>{label}</Badge> : <Badge>Checked again since then</Badge>}
        </div>
        {details.length > 0 && (
          <ul className="space-y-2">
            {details.map(({ text, order_id: order, order_code: code }, n) => (
              <li key={n} className="break-words border-l-2 border-border pl-3">
                <p>{text}</p>
                {typeof order === "string" && <Link className="inline-flex min-h-11 items-center font-semibold text-primary" href={`/orders/${order}`}>{orderName(code, order)}</Link>}
              </li>
            ))}
          </ul>
        )}
        {more > 0 && <p>{count(more, "more is not in this list", "more are not in this list")}.</p>}
        {run.changed > 0 && <p>{count(run.changed, "was not up to date in our books. The check put it right.", "were not up to date in our books. The check put them right.")}</p>}
        <p className="text-muted">
          Compared {formatDateTime(run.finished_at ?? run.started_at)}{run.differences > 0 && run.checked > 0 && `: ${count(run.checked, "payment or refund", "payments and refunds")}`}
        </p>
        {last && children}
      </Card>
    </article>
  );
}
