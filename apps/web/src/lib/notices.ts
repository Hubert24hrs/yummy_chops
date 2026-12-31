"use client";

import type { PersonalNotice } from "@gudmeal/api-client";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef } from "react";
import { useApi } from "./api";
import { useAuth } from "./auth";

// The list of notices (ADR-0044): the same news that a phone shows, also for people who only use the website.
const LIST = ["notices"];
const UNREAD = ["unread-notices"];
const LOOK_AGAIN_MS = 60_000;

/** The page that a notice is about, the same one that a tap on the phone's opens in the app. */
export function noticePath({ kind, data }: Pick<PersonalNotice, "kind" | "data">): string | null {
  switch (kind) {
    case "order": return data.order_id ? `/orders/${data.order_id}` : null;
    case "group_order": return data.group_order_id ? `/group/${data.group_order_id}` : null;
    case "support": return data.ticket_id ? `/support/${data.ticket_id}` : "/support";
    case "plus": return "/plus";
    case "rewards": return "/rewards";
    default: return null; // a sign-up that was answered, or something newer than this page
  }
}

/** The newest 50. */
export function useNotices(refetchInterval: number | false = false) {
  const { user } = useAuth();
  const api = useApi();
  return useQuery({
    queryKey: LIST, queryFn: () => api.me.notifications("customer"), enabled: Boolean(user),
    networkMode: "always", refetchOnReconnect: true, refetchOnMount: "always", refetchInterval,
  });
}

/** How many are new, for the dot at the bell. */
export function useUnreadNotices(): number {
  const { user } = useAuth();
  const api = useApi();
  const count = useQuery({
    queryKey: UNREAD, queryFn: () => api.me.unreadNotifications("customer"), enabled: Boolean(user),
    refetchInterval: LOOK_AGAIN_MS, refetchOnWindowFocus: true,
  });
  return count.data?.unread ?? 0;
}

/** Says that these (without `ids`: all of them) were read, on every device. When it fails they stay new until the next time. */
export function useReadNotices(): (ids?: string[]) => Promise<void> {
  const api = useApi();
  const qc = useQueryClient();
  return useCallback(async (ids) => {
    try {
      const left = await api.me.readNotifications(ids, "customer");
      await qc.cancelQueries({ queryKey: UNREAD }); // one that was asked for before would bring the dot back
      qc.setQueryData(UNREAD, left);
      const now = new Date().toISOString();
      qc.setQueryData<PersonalNotice[]>(LIST, (list) => list?.map((n) => (!ids || ids.includes(n.id) ? { ...n, read_at: n.read_at ?? now } : n)));
    } catch { /* not worth a message */ }
  }, [api, qc]);
}

/** What is on the page that a notice is about is no news any more. `news`: what the page shows, undefined while it is read;
 * when it changes, there may be another notice about it. */
export function useSeen(about: (notice: PersonalNotice) => boolean, news: string | undefined) {
  const { data, refetch } = useNotices();
  const read = useReadNotices();
  const shown = useRef(news);
  useEffect(() => {
    if (shown.current === news) return;
    const changed = shown.current !== undefined;
    shown.current = news;
    if (changed) void refetch();
  }, [news, refetch]);
  const unread = data?.filter((n) => !n.read_at && about(n)).map((n) => n.id).join(" ");
  useEffect(() => { if (unread) void read(unread.split(" ")); }, [unread, read]);
}
