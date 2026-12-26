"use client";

import { Card, ErrorState, Select, Skeleton } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { howLong } from "@/components/alerts";
import { Figure, minutes } from "@/components/figure";
import { TryingAgain } from "@/components/trying-again";
import { useApi } from "@/lib/api";
import { SAYS_SO } from "@/lib/asking";

/** How fast we answer and solve, what people ask about, and who solved it. */
export function SupportFigures() {
  const api = useApi();
  const [days, setDays] = useState(30);
  const stats = useQuery({ queryKey: ["tickets", "stats", days], queryFn: () => api.admin.supportStats(days), refetchInterval: 60_000, ...SAYS_SO });
  const s = stats.data;
  return (
    <section aria-label="How we are doing" className="space-y-3">
      <div className="w-44 max-w-full">
        <Select value={days} onChange={(e) => setDays(Number(e.target.value))} aria-label="Figures of">
          {[7, 30, 90].map((n) => <option key={n} value={n}>The last {n} days</option>)}
        </Select>
      </div>
      {stats.isError && s && <TryingAgain what="These figures" />}
      {!s ? (stats.isFetching ? <Skeleton className="h-28" /> : <ErrorState message={stats.error?.message ?? "Unavailable"} onRetry={() => stats.refetch()} />) : (
        <>
          <div className="grid grid-cols-1 gap-3 min-[400px]:grid-cols-2 lg:grid-cols-4">
            <Figure label="Requests" value={s.opened} hint={`${s.solved} solved`} />
            <Figure label="First answer" value={minutes(s.first_answer_minutes)} hint="Half of them came sooner" />
            <Figure label="Answered in time" value={s.on_time_percent == null ? null : `${s.on_time_percent}%`} hint="Of the first answers" />
            <Figure label="Solved after" value={s.solve_hours == null ? null : s.solve_hours < 1 ? "Under 1 hour" : howLong(Math.round(s.solve_hours * 60))} hint="Half of them sooner" />
            <Figure label="Overdue" value={s.overdue} hint="Of these requests, now" tone={s.overdue ? "danger" : undefined} />
            <Figure label="How people rate our help" value={s.rating == null ? null : `${s.rating.toFixed(1)} of 5`} hint={s.ratings === 1 ? "1 rating" : `${s.ratings} ratings`} />
          </div>
          {(s.by_category.length > 0 || s.by_person.length > 0) && (
            <details>
              <summary className="flex min-h-11 cursor-pointer items-center text-sm font-semibold text-primary-strong">What they were about, and who had them</summary>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <Card className="p-4 text-sm">
                  <h2 className="mb-2 font-semibold">About</h2>
                  <dl className="space-y-1">
                    {s.by_category.map((c) => <div key={c.category} className="flex justify-between gap-3"><dt className="min-w-0 break-words">{c.label}</dt><dd className="tabular-nums">{c.count}</dd></div>)}
                  </dl>
                </Card>
                <Card className="p-4 text-sm">
                  <h2 className="mb-2 font-semibold">Who had them</h2>
                  <dl className="space-y-1">
                    {s.by_person.map((p) => (
                      <div key={p.uid} className="flex justify-between gap-3">
                        <dt className="min-w-0 break-words">{p.name ?? "Somebody of our team"}</dt>
                        <dd className="text-right">{p.requests}, {p.solved} solved{p.rating != null && `, rated ${p.rating.toFixed(1)}`}</dd>
                      </div>
                    ))}
                  </dl>
                </Card>
              </div>
            </details>
          )}
        </>
      )}
    </section>
  );
}
