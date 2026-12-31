"use client";

import { formatWhen } from "@gudmeal/api-client";
import { Badge, EmptyState, ErrorState, Skeleton, cn } from "@gudmeal/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { use, useEffect } from "react";
import { useApi } from "@/lib/api";
import { branchLine } from "@/lib/branch";
import { noticePath } from "@/lib/notices";
import { useMyShops } from "@/lib/shops";

/** So many come from the server at most (`inbox` in services/notices.py). */
const MOST = 50;

/** News for the people of a shop, the newest first. Seeing the list marks all of it as read; what was new still stands out. */
export default function NoticesPage({ params }: { params: Promise<{ rid: string }> }) {
  const { rid } = use(params);
  const api = useApi();
  const qc = useQueryClient();
  const notices = useQuery({ queryKey: ["notices"], queryFn: () => api.me.notifications("shop"), refetchInterval: 60_000, refetchOnWindowFocus: false });
  const mine = useMyShops().data ?? [];
  const list = notices.data;
  const unread = list?.filter((n) => !n.read_at).map((n) => n.id).join(" ");
  useEffect(() => {
    if (!unread) return;
    // Not a word when it fails: they stay new, and are marked the next time.
    api.me.readNotifications(undefined, "shop").then((left) => qc.setQueryData(["unread-notices"], left), () => undefined);
  }, [api, qc, unread]);
  /** The notices are for all the shops and branches of this person. */
  const where = (shop?: string) => {
    const other = shop === rid ? undefined : mine.find((m) => m.restaurant.id === shop)?.restaurant;
    return other && `${other.name}, ${branchLine(other)}`;
  };
  return (
    <div className="max-w-3xl space-y-4">
      <h2 className="font-display text-2xl">Notices</h2>
      {notices.isLoading ? <Skeleton className="h-64" /> : !list ? (
        <ErrorState message={notices.error?.message ?? "Unavailable"} onRetry={() => notices.refetch()} />
      ) : list.length === 0 ? (
        <EmptyState title="Nothing yet" body="News about your orders shows up here." />
      ) : (
        <ul className="divide-y divide-border overflow-hidden rounded-lg border border-border bg-surface">
          {list.map((n) => (
            <li key={n.id}>
              <Link href={noticePath(n, rid)} className={cn("block space-y-1 p-4 text-sm hover:bg-surface-muted", !n.read_at && "bg-primary-soft")}>
                <span className="flex flex-wrap items-center gap-2">
                  <span className={cn(!n.read_at && "font-semibold")}>{n.title}</span> {!n.read_at && <Badge tone="danger">New</Badge>}
                </span>
                <span className="block break-words">{n.body}</span>
                <span className="block text-xs text-muted">{[formatWhen(n.created_at), where(n.data.restaurant_id)].filter(Boolean).join(" · ")}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
      {list && list.length >= MOST && <p className="text-sm text-muted">These are the newest {MOST}.</p>}
    </div>
  );
}
