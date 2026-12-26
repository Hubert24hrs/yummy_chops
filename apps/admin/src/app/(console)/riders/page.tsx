"use client";

import { formatWhen, type RiderProfile } from "@gudmeal/api-client";
import { Badge, DataTable, ErrorState, Skeleton } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { orDash, percent } from "@/components/figure";
import { useSortBy, type Way } from "@/components/sort-by";
import { TryingAgain } from "@/components/trying-again";
import { useApi } from "@/lib/api";
import { SAYS_SO } from "@/lib/asking";
import { LiveRidersMap } from "./live-map";
import { RiderStatus, RiderStep, ordersNow } from "./rider-status";

const WAYS: [Way<RiderProfile>, ...Way<RiderProfile>[]] = [
  { label: "Name", of: (r) => r.name },
  { label: "Fewest jobs taken first", of: (r) => r.record?.acceptance_rate },
  { label: "Least often on time first", of: (r) => r.record?.on_time_rate },
  { label: "Most jobs given back first", of: (r) => r.record?.handed_back, down: true },
  { label: "Most complaints first", of: (r) => r.record?.complaints, down: true },
  { label: "Lowest rating first", of: (r) => (r.rating_count ? r.rating : null) },
];

export default function RidersPage() {
  const api = useApi();
  const list = useQuery({ queryKey: ["riders"], queryFn: () => api.admin.riders(), refetchInterval: 20_000, ...SAYS_SO });
  const { sorted, sortBy } = useSortBy(list.data ?? [], WAYS);
  return (
    <div tabIndex={-1} className="space-y-4 outline-none">
      <h1 className="font-display text-3xl">Riders</h1>
      <LiveRidersMap />
      {!list.data ? (list.isFetching ? <Skeleton className="h-96" /> : <ErrorState message={list.error?.message ?? "Unavailable"} onRetry={() => list.refetch()} />) : (
        <>
          {list.isError && <TryingAgain what="The riders" />}
          <p className="text-sm text-muted">The figures are of the last 30 days, and are worked out every night. A rider&apos;s own page shows how they are doing now.</p>
          {sortBy}
          <DataTable rows={sorted} rowKey={(r) => r.uid} empty="No riders yet" columns={[
            { key: "name", header: "Rider", render: (r) => (
              <>
                <Link href={`/riders/${r.uid}`} className="inline-flex min-h-11 items-center font-semibold text-primary-strong">{r.name}</Link>
                <span className="block text-xs text-muted first-letter:uppercase">{r.vehicle}</span>
              </>
            ) },
            { key: "now", header: "Now", render: (r) => (
              <>
                {r.is_online ? <Badge tone="success">Online</Badge> : <Badge>Offline</Badge>}
                {ordersNow(r) && <span className="block text-xs">{ordersNow(r)}</span>}
                {r.last_location_at && <span className="block text-xs text-muted">Seen {formatWhen(r.last_location_at)}</span>}
              </>
            ) },
            { key: "delivered", header: "Delivered", className: "tabular-nums", render: (r) => r.record?.delivered ?? <span className="text-xs text-muted">No data yet</span> },
            { key: "taken", header: "Jobs taken", className: "tabular-nums", render: (r) => orDash(percent(r.record?.acceptance_rate)) },
            { key: "on-time", header: "On time", className: "tabular-nums", render: (r) => orDash(percent(r.record?.on_time_rate)) },
            { key: "missed", header: "Missed", className: "tabular-nums", render: (r) => orDash(r.record?.missed) },
            { key: "back", header: "Gave back", className: "tabular-nums", render: (r) => orDash(r.record?.handed_back) },
            { key: "away", header: "Did not come", className: "tabular-nums", render: (r) => orDash(r.record?.taken_away) },
            { key: "complaints", header: "Complaints", className: "tabular-nums", render: (r) => orDash(r.record?.complaints) },
            { key: "rating", header: "Rating", className: "tabular-nums", render: (r) => orDash(r.rating_count ? `${r.rating.toFixed(1)} (${r.rating_count})` : null) },
            { key: "status", header: "Status", render: (r) => <RiderStatus status={r.status} /> },
            { key: "actions", header: "", render: (r) => <RiderStep uid={r.uid} name={r.name} status={r.status} /> },
          ]} />
        </>
      )}
    </div>
  );
}
