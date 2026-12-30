"use client";

import { formatWhen, type AdminRiderRecord } from "@gudmeal/api-client";
import { Badge, Card, DataTable, ErrorState, Select, Skeleton } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { Phone } from "lucide-react";
import Link from "next/link";
import { use, useState } from "react";
import { CantOpen } from "@/components/cant-open";
import { Figure, FigureRows, minutes, orDash, percent } from "@/components/figure";
import { JobBadge } from "@/components/job-badge";
import { useApi } from "@/lib/api";
import { SAYS_SO } from "@/lib/asking";
import { useCan } from "@/lib/can";
import { usePageName } from "@/lib/title";
import { IdCardLink, RiderStatus, RiderStep, SIGN_UP_AGAIN, ordersNow, turnedDown } from "../rider-status";

const DAYS = [7, 30, 90];

/** How a rider is doing, and the jobs behind it (ADR-0043). There is no score, and the rider sees the same figures. */
export default function RiderPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const api = useApi();
  const can = useCan();
  const [days, setDays] = useState(30);
  const over = (n: number) => ({ queryKey: ["riders", "record", id, n], queryFn: () => api.admin.riderRecord(id, n), ...SAYS_SO });
  const usual = useQuery(over(30)); // who it is stays on the page while the figures of other days are read
  const chosen = useQuery(over(days));
  const list = useQuery({ queryKey: ["riders"], queryFn: () => api.admin.riders(), refetchInterval: 20_000, ...SAYS_SO }); // their number, and what they do now
  const known = chosen.data ?? usual.data;
  usePageName(known && `Rider ${known.rider.name}`);
  if (!known) {
    return usual.isFetching ? <Skeleton className="h-96" /> : <CantOpen what="rider" error={usual.error} list={["/riders", "All riders"]} onRetry={() => usual.refetch()} />;
  }

  const { name, status, kyc_status: kyc } = known.rider;
  const refused = turnedDown({ status, kyc });
  const now = list.data?.find((r) => r.uid === id);
  return (
    <div tabIndex={-1} className="space-y-6 outline-none">
      <div>
        <Link href="/riders" className="inline-flex min-h-11 items-center text-sm font-semibold text-primary-strong">All riders</Link>
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="min-w-0 break-words font-display text-3xl">{name}</h1>
          <RiderStatus status={status} kyc={kyc} />
          {now && status === "active" && (now.is_online ? <Badge tone="success">Online</Badge> : <Badge>Offline</Badge>)}
          <div className="ml-auto"><RiderStep uid={id} name={name} status={status} kyc={kyc} /></div>
        </div>
        {!now && list.isError && <ErrorState message={list.error.message} onRetry={() => list.refetch()} />}
        {now && (
          <p className="text-sm text-muted first-letter:uppercase">
            {[
              now.vehicle, ordersNow(now), now.last_location_at && `seen ${formatWhen(now.last_location_at)}`,
              `${now.completed_deliveries.toLocaleString("en-NG")} delivered since they started`,
            ].filter(Boolean).join(" · ")}
          </p>
        )}
        <p className="flex flex-wrap items-center gap-x-4 text-sm font-semibold text-primary-strong">
          {now?.phone && <a href={`tel:${now.phone}`} className="inline-flex min-h-11 items-center gap-1"><Phone className="size-4 shrink-0" aria-hidden="true" /> Call: {now.phone}</a>}
          {status !== "pending" && !refused && <IdCardLink uid={id} name={name}>ID card</IdCardLink>}
          {can("support:manage") && <Link href={`/support?show=every&rider=${encodeURIComponent(id)}`} className="inline-flex min-h-11 items-center">What they asked, and requests about their orders</Link>}
        </p>
      </div>
      {(status === "pending" || refused) && (
        <p role="status" className="rounded-md bg-accent-soft p-3 text-sm">{refused ? SIGN_UP_AGAIN : "Their ID card is not verified yet, so they can't go online."}</p>
      )}
      <section aria-labelledby="how-they-do" className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 id="how-they-do" className="font-display text-2xl">How they are doing</h2>
          <div className="w-44 max-w-full">
            <Select aria-label="Figures of" value={days} onChange={(e) => setDays(Number(e.target.value))}>
              {DAYS.map((n) => <option key={n} value={n}>The last {n} days</option>)}
            </Select>
          </div>
        </div>
        {chosen.isError && <ErrorState message={chosen.error.message} onRetry={() => chosen.refetch()} />}
        {chosen.isPending && <Skeleton className="h-64" />}
        {chosen.data && <Doing record={chosen.data} />}
      </section>
    </div>
  );
}

function Doing({ record: r }: { record: AdminRiderRecord }) {
  return (
    <>
      <p className="text-sm text-muted">The rider sees the same figures in their app.</p>
      <div className="grid grid-cols-1 gap-3 min-[400px]:grid-cols-2 lg:grid-cols-4">
        <Figure label="Orders delivered" value={r.delivered} />
        <Figure label="Jobs taken" value={percent(r.acceptance_rate)} hint={`${r.accepted} of ${r.offers} that they took, turned down or missed`} />
        <Figure label="On time" value={percent(r.on_time_rate)} hint="At the door as soon as they could be. A slow shop does not count against them" />
        <Figure label="On the way to the shop" value={minutes(r.to_shop_minutes)} hint="From taking the job. Half of them sooner" />
        <Figure label="Waited at the shop" value={minutes(r.wait_at_shop_minutes)} hint="Until they had it. That is up to the shop" />
        <Figure label="Missed" value={r.missed} hint="Asked with the app open, and no answer" />
        <Figure label="Turned down" value={r.declined} />
        <Figure label="Gave back" value={r.handed_back} hint="Took the job, but did not collect it" />
        <Figure label="Did not come" value={r.taken_away} hint="Not at the shop in time: another rider was called" />
        <Figure label="Complaints" value={r.complaints} hint="From customers, about the rider" />
        <Figure label="Rating" value={r.rating_count ? `${r.rating.toFixed(1)} of 5` : null} hint={r.rating_count === 1 ? "1 rating in all" : `${r.rating_count} ratings in all`} />
      </div>
      <Card className="max-w-xl p-5 text-sm">
        <h3 className="mb-2 font-semibold">Why they turned jobs down or gave them back</h3>
        <FigureRows rows={r.reasons.map(({ text, count }) => [text, count])} none="They gave no reason, or had none to give." />
      </Card>
      <h3 className="font-semibold">Their jobs</h3>
      <DataTable rows={r.jobs} rowKey={(job) => job.id} empty="No jobs in these days" columns={[
        { key: "asked", header: "Asked", render: (job) => formatWhen(job.offered_at) },
        { key: "taken", header: "Taken", render: (job) => orDash(job.accepted_at && formatWhen(job.accepted_at)) },
        { key: "order", header: "Order", render: (job) => orDash(job.code && <Link href={`/orders/${job.order_id}`} className="inline-flex min-h-11 items-center font-semibold text-primary-strong">#{job.code}</Link>) },
        { key: "from", header: "From", render: (job) => orDash(job.shop) },
        { key: "what", header: "What happened", render: (job) => (
          <>
            <JobBadge status={job.status} by={job.ended_by} unseen={job.unseen} />
            {job.reason && <span className="mt-1 block break-words text-muted">“{job.reason}”</span>}
          </>
        ) },
      ]} />
      {r.jobs.length >= 100 && <p className="text-sm text-muted">These are the latest {r.jobs.length}.</p>}
    </>
  );
}
