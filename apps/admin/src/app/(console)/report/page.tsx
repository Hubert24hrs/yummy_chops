"use client";

import { ApiError, formatNaira, lagosDay, type MoneyReport } from "@gudmeal/api-client";
import { Button, Card, ErrorState, Field, Input, Skeleton, Stat } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { useState } from "react";
import { useApi } from "@/lib/api";
import { SAYS_SO } from "@/lib/asking";
import { useStep } from "@/lib/step";

function save(name: string, file: Blob) {
  const url = URL.createObjectURL(file);
  Object.assign(document.createElement("a"), { href: url, download: name }).click();
  URL.revokeObjectURL(url);
}

/** What came in, what went out and what is left of some days, for the accountant (ADR-0041). */
export default function ReportPage() {
  const api = useApi();
  const today = lagosDay();
  const [from, setFrom] = useState(`${today.slice(0, 8)}01`);
  const [to, setTo] = useState(today);
  const chosen = from >= "2000" && to >= "2000"; // while somebody types a year, it still begins with zeros
  const report = useQuery({ queryKey: ["money-report", from, to], queryFn: () => api.admin.moneyReport(from, to), enabled: chosen, ...SAYS_SO });
  const [saved, setSaved] = useState<string | null>(null);
  const file = useStep(async () => {
    const name = `yummy-chops-${from}-${to}.csv`;
    save(name, await api.admin.bookingsFile(from, to));
    return name;
  }, setSaved);
  const choose = (set: (day: string) => void) => (e: { target: { value: string } }) => { file.clear(); setSaved(null); set(e.target.value); };
  // Something about these days, and nothing that a second try could change.
  const wrong = report.error instanceof ApiError && report.error.details.field ? report.error.message : undefined;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-display text-3xl">Report</h1>
        <p className="text-sm text-muted">What came in, what went out and what is left, from our books. Whole days in Nigerian time.</p>
      </div>
      <Card className="space-y-3 p-5">
        <div className="flex flex-wrap items-end gap-3">
          <Field label="From" htmlFor="report-from"><Input id="report-from" type="date" value={from} max={today} onChange={choose(setFrom)} /></Field>
          <Field label="To" htmlFor="report-to"><Input id="report-to" type="date" value={to} max={today} onChange={choose(setTo)} /></Field>
          <Button variant="outline" className="min-h-11" loading={file.busy} disabled={!chosen || !!wrong} onClick={() => file.run()}>
            {!file.busy && <Download className="size-4" aria-hidden="true" />} Download every booking
          </Button>
        </div>
        {wrong && <p role="alert" className="text-sm font-semibold text-danger">{wrong}</p>}
        <p className="text-xs text-muted">Every line of our books on these days, as a file for a spreadsheet (CSV).</p>
        <p role="status" className="text-sm font-semibold">{saved && `Saved as ${saved}.`}</p>
        {file.error && <ErrorState message={file.error.message} />}
      </Card>
      {report.data ? <Numbers report={report.data} />
        : !chosen ? <p className="text-sm">Choose the first and the last day.</p>
          : report.isFetching ? <Skeleton className="h-96" />
            : !wrong && <ErrorState message={report.error?.message ?? "Unavailable"} onRetry={() => report.refetch()} />}
    </div>
  );
}

function Numbers({ report: r }: { report: MoneyReport }) {
  return (
    <>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Orders completed" value={r.orders_completed.toLocaleString("en-NG")} />
        <Stat label="Refunds" value={r.refunds.toLocaleString("en-NG")} />
      </div>
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Card className="space-y-2 p-5">
          <h2 className="font-semibold">What came in and what went out</h2>
          <Amounts lines={[
            ["Received", r.received_kobo], ["Refunded", -r.refunded_kobo], ["Kept by the payment provider", -r.provider_fees_kobo],
            ["Paid out to shops, riders and transport companies", -r.paid_out_kobo],
          ]} />
        </Card>
        <Card className="space-y-2 p-5">
          <h2 className="font-semibold">What that is made of</h2>
          <Amounts lines={[["Our result", r.result_kobo], ["VAT for the tax office", r.vat_kobo]]} />
          <h3 className="pt-2 text-sm font-semibold">The change in what we owe</h3>
          <Amounts lines={[
            ["Paid for orders under way", r.owed_change.customer], ["Shops", r.owed_change.restaurant], ["Riders", r.owed_change.rider],
            ["Transport companies", r.owed_change.carrier],
          ]} />
        </Card>
      </div>
      <p className="text-sm text-muted">
        Both lists always come to the same amount: what we received, less what went out, is our result, the VAT and the change in what we owe. A minus there means that we
        owe less than at the start of these days.
      </p>
      <Card className="space-y-2 p-5">
        <h2 className="font-semibold">Our result</h2>
        <Amounts lines={[
          ...r.income.map(({ label, amount_kobo }): Line => [label, amount_kobo]), ...r.costs.map(({ label, amount_kobo }): Line => [label, -amount_kobo]),
        ]} total={["Our result", r.result_kobo]} />
      </Card>
    </>
  );
}

type Line = [label: string, kobo: number];

/** Amounts below each other, with a minus for what is taken off. `total` is the server's as well. */
function Amounts({ lines, total }: { lines: Line[]; total?: Line }) {
  return (
    <dl className="text-sm">
      {[...lines, ...(total ? [total] : [])].map((line, i) => (
        <div key={i} className={`flex justify-between gap-4 border-b border-border py-2 last:border-0 ${line === total ? "font-semibold" : ""}`}>
          <dt className="min-w-0">{line[0]}</dt><dd className="shrink-0 tabular-nums">{formatNaira(line[1])}</dd>
        </div>
      ))}
    </dl>
  );
}
