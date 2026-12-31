"use client";

import { formatWhen, type PersonalNotice } from "@gudmeal/api-client";
import { Badge, ErrorState, Skeleton, cn } from "@gudmeal/ui";
import { BellOff, ChevronRight } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { RequireAuth } from "@/components/require-auth";
import { EmptyBlock } from "@/components/storefront";
import { noticePath, useNotices, useReadNotices } from "@/lib/notices";

export default function NoticesPage() {
  return <RequireAuth><Notices /></RequireAuth>;
}

/** The newest news about somebody's orders, money and requests: for whoever has no phone notices, or swiped them away. */
function Notices() {
  const list = useNotices(60_000);
  const read = useReadNotices();
  // What was new when it was shown keeps its mark while the page is open, although it counts as read from then on.
  const [fresh, setFresh] = useState<string[]>([]);
  const unread = list.data?.filter((n) => !n.read_at).map((n) => n.id).join(" ");
  useEffect(() => {
    if (!unread) return;
    setFresh((ids) => [...ids, ...unread.split(" ")]);
    void read(); // all of them: the older ones that are not on the page would keep the dot at the bell for ever
  }, [unread, read]);

  return (
    <div className="container-page max-w-3xl space-y-6 pb-28 pt-6 md:pb-12">
      <div>
        <h1 className="text-4xl font-black tracking-tight">Notices</h1>
        <Link href="/account#notices" className="inline-flex min-h-11 items-center font-semibold text-primary underline">Choose what we send you</Link>
      </div>
      {list.data ? (
        list.data.length === 0 ? (
          <EmptyBlock icon={<BellOff className="size-8" aria-hidden="true" />} title="Nothing yet" body="News about your orders shows up here." />
        ) : (
          <ul className="divide-y divide-border overflow-hidden rounded-2xl border border-border bg-surface">
            {list.data.map((n) => <li key={n.id}><Notice notice={n} isNew={!n.read_at || fresh.includes(n.id)} /></li>)}
          </ul>
        )
      ) : list.error ? (
        <ErrorState message={list.error.message} onRetry={() => list.refetch()} />
      ) : <Skeleton className="h-64" />}
    </div>
  );
}

function Notice({ notice: n, isNew }: { notice: PersonalNotice; isNew: boolean }) {
  const page = noticePath(n);
  const body = (
    <>
      <span className="min-w-0 flex-1 space-y-1">
        <span className="flex flex-wrap items-center gap-2">
          <span className={cn("break-words", isNew ? "font-extrabold" : "font-semibold")}>{n.title}</span>
          {isNew && <Badge tone="danger">New</Badge>}
        </span>
        <span className="block break-words text-sm">{n.body}</span>
        <span className="block text-xs text-muted">{formatWhen(n.created_at)}</span>
      </span>
      {page && <ChevronRight className="size-5 shrink-0 text-muted" aria-hidden="true" />}
    </>
  );
  const row = cn("flex items-center gap-3 p-4", isNew && "bg-primary-soft");
  return page ? <Link href={page} className={cn(row, "hover:bg-surface-muted")}>{body}</Link> : <div className={row}>{body}</div>;
}
