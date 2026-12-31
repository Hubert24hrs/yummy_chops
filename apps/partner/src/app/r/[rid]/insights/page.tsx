"use client";

import { formatDateTime, formatDayLabel, formatNaira, type Analytics, type ShopOrderCounts } from "@gudmeal/api-client";
import { BarChart, Card, ErrorState, Select, Skeleton, Stat } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { use, useState, type ReactNode } from "react";
import { useApi } from "@/lib/api";

/** What "late" means. Our team sets how many minutes don't matter. */
const late = (minutes?: number) =>
  minutes ? `Ready more than ${minutes} ${minutes === 1 ? "minute" : "minutes"} after the time you said first.` : "Ready after the time you said first.";
const COUNTS: [key: keyof ShopOrderCounts, label: string, explanation: string][] = [
  ["received", "Orders that reached you", "All of them, without the ones that our team left out."],
  ["accepted", "Taken", "You said yes to them."],
  ["rejected", "Turned down", "You said that you can't do them."],
  ["unanswered", "Not answered", "Nobody answered in time, so the customer got the money back."],
  ["called_off", "Called off after you took them", "You could not finish them, or the customer cancelled because something was sold out."],
  ["cancelled_by_customers", "Cancelled by customers", "For a reason of their own. They don't count against you."],
  ["sold_out", "Something was sold out", "You found out after you had taken the order."],
  ["late", "Late", ""], // see `late`
  ["completed", "Finished", "The customer has them."],
  ["wrong", "Something missing or wrong", "You paid the customer's refund."],
  ["not_counted", "Left out", "Our team looked into them. They count neither for nor against you."],
];
/** In the words that a customer chose from. */
const COMPLAINTS: Record<string, string> = {
  missing_item: "Something is missing", wrong_order: "The wrong thing came", damaged: "It came damaged or spilled", quality: "Not good, or not fresh",
  substitution: "Something was replaced without asking me", shop: "The shop",
};
const percent = (share: number) => `${Math.round(share * 100)}%`;
const minutes = (n: number) => (n < 1 ? "Under 1 min" : `${Math.round(n)} min`);
/** Today is at the end of the chart. */
const toTheEnd = (box: HTMLDivElement | null) => { if (box) box.scrollLeft = box.scrollWidth; };

export default function InsightsPage({ params }: { params: Promise<{ rid: string }> }) {
  const { rid } = use(params);
  const api = useApi();
  const [days, setDays] = useState(30);
  const a = useQuery({ queryKey: ["analytics", rid, days], queryFn: () => api.partner.analytics(rid, days) });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="font-display text-2xl">Insights</h2>
        <label className="flex items-center gap-2 text-sm">Period
          <span className="w-36">
            <Select value={days} onChange={(e) => setDays(Number(e.target.value))}>
              {[7, 30, 90].map((n) => <option key={n} value={n}>Last {n} days</option>)}
            </Select>
          </span>
        </label>
      </div>
      {a.isLoading ? <Skeleton className="h-80" /> : !a.data ? (
        <ErrorState message={a.error?.message ?? "Unavailable"} onRetry={() => a.refetch()} />
      ) : (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Stat label="Gross sales" value={formatNaira(a.data.gross_sales_kobo)} hint={`${a.data.orders_completed} completed orders`} />
            <Stat label="Your earnings" value={formatNaira(a.data.net_earnings_kobo)} hint={`after ${formatNaira(a.data.commission_kobo)} commission and the refunds that you paid`} />
            <Stat label="Average order" value={formatNaira(a.data.average_order_kobo)} />
            <Stat label="Next 7 days (forecast)" value={`${a.data.forecast_next_7_days_orders} orders`} hint="Estimated from your latest orders" />
          </div>
          <Card className="p-5">
            <h3 className="mb-4 font-semibold">Daily sales</h3>
            {/* Three months of days are too many for a phone: they scroll. Each period starts at its newest day. */}
            <div key={days} ref={toTheEnd} className="overflow-x-auto" tabIndex={0} role="group" aria-label="Daily sales, day by day">
              <div className="pt-7" style={{ minWidth: a.data.series.length * 14 }}>
                <BarChart label="Daily gross sales" data={a.data.series.map((s) => ({ label: formatDayLabel(s.date), value: s.gross_kobo }))} format={formatNaira} />
              </div>
            </div>
          </Card>
          <Orders of={a.data} />
          <div className="grid gap-4 lg:grid-cols-2">
            <Card className="p-5">
              <h3 className="mb-3 font-semibold">Top items</h3>
              <Numbers rows={a.data.top_items.map((t) => [t.name, `${t.quantity} sold`])} none="Sales data appears after your first completed orders." />
            </Card>
            {a.data.reasons && (
              <Card className="p-5">
                <h3 className="mb-3 font-semibold">Why you turned orders down or called them off</h3>
                <Numbers rows={a.data.reasons.map((r) => [r.text, r.count])} none="No orders turned down or called off." />
              </Card>
            )}
            {a.data.complaints && (
              <Card className="p-5">
                <h3 className="mb-3 font-semibold">What customers complained about</h3>
                <Numbers rows={Object.entries(a.data.complaints).map(([what, n]) => [COMPLAINTS[what] ?? what.replaceAll("_", " "), n])} none="No complaints." />
                <Link href={`/r/${rid}/complaints`} className="mt-2 inline-flex min-h-11 items-center text-sm font-semibold text-primary underline">See the complaints</Link>
              </Card>
            )}
            {a.data.reviews && <Reviews of={a.data} />}
          </div>
        </>
      )}
    </div>
  );
}

/** What became of the orders. A figure that the server does not tell is left out; null: nothing to work it out from yet. */
function Orders({ of: a }: { of: Analytics }) {
  const figure = (label: string, value: number | null | undefined, show: (n: number) => string, hint: string) =>
    value !== undefined && <Stat label={label} value={value === null ? <span className="text-xl">No data yet</span> : show(value)} hint={hint} />;
  return (
    <section className="space-y-4" aria-label="How your orders went">
      <h3 className="font-semibold">How your orders went</h3>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {figure("Orders you took", a.acceptance_rate, percent, "Of the orders that you said yes or no to. Not answering in time counts as no.")}
        {figure("Orders you kept", a.keeping_rate, percent, "Of the orders you took: the ones that were not called off later because of something on your side.")}
        {figure("Late orders", a.late_rate, percent, `Of the orders you got ready. ${late(a.late_tolerance_minutes)}`)}
        {figure("Orders without a mistake", a.correct_rate, percent, "Of the finished orders: nothing missing or wrong that you had to pay for.")}
        {figure("Time to answer", a.accept_minutes, minutes, "How long an order usually waits until you take it.")}
        {figure("Time to get ready", a.prep_minutes, minutes, "What you usually need from taking an order until it is ready.")}
      </div>
      {a.orders && (
        <Card>
          <dl className="divide-y divide-border text-sm">
            {COUNTS.filter(([key]) => a.orders?.[key] !== undefined).map(([key, label, explanation]) => (
              <div key={key} className="flex items-center justify-between gap-4 px-5 py-3">
                <dt className="min-w-0"><span className="font-semibold">{label}</span><span className="block text-muted">{key === "late" ? late(a.late_tolerance_minutes) : explanation}</span></dt>
                <dd className="text-lg font-semibold tabular-nums">{a.orders?.[key]}</dd>
              </div>
            ))}
          </dl>
        </Card>
      )}
    </section>
  );
}

function Numbers({ rows, none }: { rows: [what: string, number: ReactNode][]; none: string }) {
  if (!rows.length) return <p className="text-sm text-muted">{none}</p>;
  return (
    <ul className="space-y-2 text-sm">
      {rows.map(([what, number]) => (
        <li key={what} className="flex justify-between gap-4"><span className="min-w-0 break-words">{what}</span><span className="shrink-0 tabular-nums text-muted">{number}</span></li>
      ))}
    </ul>
  );
}

function Reviews({ of: { rating, rating_count, reviews = [] } }: { of: Analytics }) {
  return (
    <Card className="p-5">
      <h3 className="font-semibold">Latest reviews</h3>
      <p className="mb-3 text-sm text-muted">{rating_count ? `${rating} of 5 stars, from ${rating_count} ${rating_count === 1 ? "rating" : "ratings"} in all` : "Nobody has rated you yet."}</p>
      <ul className="space-y-3 text-sm">
        {reviews.map((review) => (
          <li key={review.at}>
            <p className="flex flex-wrap items-center gap-x-2">
              <span aria-hidden="true" className="text-warning">{"★".repeat(review.stars)}{"☆".repeat(5 - review.stars)}</span>
              <span className="sr-only">{review.stars} of 5 stars</span>
              <span className="text-xs text-muted">{formatDateTime(review.at)}</span>
            </p>
            {review.comment && <p className="break-words">{review.comment}</p>}
          </li>
        ))}
      </ul>
    </Card>
  );
}
