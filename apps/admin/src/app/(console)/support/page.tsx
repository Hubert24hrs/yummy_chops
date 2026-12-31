"use client";

import { formatWhen, type SupportTicket } from "@gudmeal/api-client";
import { Badge, Button, EmptyState, ErrorState, Input, Skeleton, cn } from "@gudmeal/ui";
import { useInfiniteQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { AlertCard, useAlerts } from "@/components/alerts";
import { TryingAgain } from "@/components/trying-again";
import { useApi } from "@/lib/api";
import { SAYS_SO } from "@/lib/asking";
import { useCan } from "@/lib/can";
import { PRIORITY, STATUS_TONE, aboutWhat, asAlert, firstWords, howFar, isEnded, numberOf, whoAsked } from "@/lib/tickets";
import { orderName } from "@/lib/words";
import { SupportFigures } from "./figures";
import { Overdue } from "./overdue";

interface List { label: string; empty: string; ask: { status?: string; assigned_to?: string; overdue?: boolean; category?: string }; only?: (t: SupportTicket) => boolean }
/** What can be looked at. Those that are "active" come all at once, the most urgent first; the others page by page, the newest first. */
const LISTS = {
  mine: { label: "Mine", empty: "You have no open request", ask: { status: "active", assigned_to: "me" } },
  free: { label: "Not taken", empty: "Every open request is with somebody", ask: { status: "active" }, only: (t) => !t.assigned_to },
  overdue: { label: "Overdue", empty: "No request is overdue", ask: { status: "active", overdue: true } },
  // The same ones as in the alert `requests_waiting`, late or not. A rider's emergency is on top of every page instead.
  senior: { label: "For a senior", empty: "No request waits for a senior", ask: { status: "active" }, only: (t) => t.status === "escalated" && !t.emergency },
  open: { label: "All open", empty: "No open requests", ask: { status: "active" } },
  solved: { label: "Solved", empty: "No solved requests", ask: { status: "resolved" } },
  every: { label: "Every request", empty: "No requests", ask: {} },
  incidents: { label: "Incidents", empty: "No incidents", ask: { category: "operations" } },
} satisfies Record<string, List>;
/** The server sends no more open ones than this. */
const MOST = 200;

export default function SupportPage() {
  return <Suspense><Support /></Suspense>;
}

function Support() {
  const api = useApi();
  const can = useCan();
  const router = useRouter();
  const params = useSearchParams();
  const asked = params.get("show") ?? "";
  const show = Object.hasOwn(LISTS, asked) ? (asked as keyof typeof LISTS) : "open";
  // Coming from the page of a shop, or of a rider: what they asked, and the requests about orders that they carried.
  const shop = params.get("shop");
  const rider = params.get("rider");
  const about = shop ? `&shop=${encodeURIComponent(shop)}` : rider ? `&rider=${encodeURIComponent(rider)}` : "";
  const [typed, setTyped] = useState("");
  const [wanted, setWanted] = useState(""); // what was typed when "Search" was pressed; only this page knows it
  const { ask, only, empty }: List = LISTS[show];
  const incidents = show === "incidents";
  // A number is looked for among all requests, whichever list is chosen.
  const query = wanted ? { q: wanted } : { ...ask, restaurant_id: shop ?? undefined, rider_id: rider ?? undefined };
  const paged = !wanted && ask.status !== "active";
  const list = useInfiniteQuery({
    queryKey: ["tickets", "list", query],
    queryFn: ({ pageParam }) => api.admin.tickets({ ...query, before: pageParam }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => (paged ? last.at(-1)?.created_at : undefined),
    refetchInterval: 30_000, ...SAYS_SO,
  });
  const all = list.data?.pages.flat() ?? [];
  const rows = only && !wanted ? all.filter(only) : all;
  // An open alert says more here than the request that it is kept as: whom to call, and for how long it goes on.
  const open = useAlerts().data?.items.filter((a) => (!shop || a.shop?.id === shop) && (!rider || a.rider?.id === rider)) ?? [];
  const alerts = [...open, ...rows.filter((t) => !open.some((a) => a.id === t.id)).map((t) => asAlert(t))];
  const search = (what: string) => { setTyped(what); setWanted(what.trim()); };
  const choose = (list: string, whose = about) => {
    search("");
    router.replace(`/support?show=${list}${whose}`);
  };

  return (
    <div className="space-y-6">
      <h1 className="font-display text-3xl">Support</h1>
      <SupportFigures />
      <section aria-label="Requests" className="space-y-4">
        <div role="group" aria-label="Which ones" className="flex flex-wrap gap-2">
          {Object.entries(LISTS).map(([key, { label }]) => {
            const chosen = !wanted && show === key;
            return (
              <button key={key} type="button" aria-pressed={chosen} onClick={() => choose(key)}
                className={cn("min-h-11 rounded-full border px-4 text-sm font-semibold", chosen ? "border-primary bg-primary text-on-primary" : "border-border bg-surface hover:bg-surface-muted")}>
                {label}
              </button>
            );
          })}
        </div>
        {incidents ? (
          <p className="text-sm text-muted">
            What the order watch and our team found, also when it is solved.{!can("payments:read") && " Alerts about money are only here for those who may see payments."}
          </p>
        ) : (
          <form role="search" className="space-y-1.5" onSubmit={(e) => { e.preventDefault(); search(typed); }}>
            <label htmlFor="find-request" className="text-sm font-semibold">Find a request</label>
            <div className="flex flex-wrap gap-2">
              <div className="w-72 max-w-full">
                <Input id="find-request" type="search" autoComplete="off" maxLength={120} aria-describedby="find-request-by" value={typed} onChange={(e) => setTyped(e.target.value)} />
              </div>
              <Button type="submit" variant="outline" className="min-h-11" disabled={!typed.trim()}>Search</Button>
              {wanted && <Button variant="ghost" className="min-h-11" onClick={() => search("")}>Back to the list</Button>}
            </div>
            <p id="find-request-by" className="text-xs text-muted">Its number, the code of an order, or a payment reference.</p>
            {can("users:read") && (
              <p className="text-sm">Only a name or a phone number? <Link href="/customers" className="inline-flex min-h-11 items-center font-semibold text-primary-strong">Find the customer</Link></p>
            )}
          </form>
        )}
        {shop && !wanted && (
          <p className="flex flex-wrap items-center gap-x-3 text-sm">
            Only about {rows.find((t) => t.restaurant_name)?.restaurant_name ?? "one shop"}.
            <button type="button" className="min-h-11 font-semibold text-primary-strong" onClick={() => choose(show, "")}>Show those about all shops</button>
          </p>
        )}
        {rider && !wanted && (
          <p className="flex flex-wrap items-center gap-x-3 text-sm">
            Only what {riderIn(rows, rider)} asked, and requests about orders that they carried.
            <button type="button" className="min-h-11 font-semibold text-primary-strong" onClick={() => choose(show, "")}>Show everybody&apos;s requests</button>
          </p>
        )}
        {list.isError && list.data && <TryingAgain what="This list" />}
        {!list.data ? (
          list.isFetching ? <Skeleton className="h-64" /> : <ErrorState message={list.error?.message ?? "Unavailable"} onRetry={() => list.refetch()} />
        ) : (incidents ? alerts : rows).length === 0 ? (
          <EmptyState title={wanted ? "Nothing found" : empty} body={wanted ? "Please check what you typed. A name or a phone number is found on the Customers page." : undefined} />
        ) : incidents ? (
          <div className="grid grid-cols-1 items-start gap-3 lg:grid-cols-2">{alerts.map((a) => <AlertCard key={a.id} alert={a} />)}</div>
        ) : (
          <ul className="space-y-3">{rows.map((t) => <Row key={t.id} ticket={t} />)}</ul>
        )}
        {!wanted && !paged && all.length >= MOST && <p className="text-sm text-muted">These are the {MOST} most urgent open requests. There may be more.</p>}
        {list.hasNextPage && (
          <Button variant="outline" className="min-h-11" loading={list.isFetchingNextPage} onClick={() => list.fetchNextPage()}>Show older ones</Button>
        )}
        {paged && rows.length > 0 && !list.hasNextPage && <p className="text-sm text-muted">There are no older ones.</p>}
      </section>
    </div>
  );
}

/** What this rider is called, as far as the requests say it. */
const riderIn = (rows: SupportTicket[], uid: string): string =>
  rows.find((t) => t.rider_id === uid && t.rider_name)?.rider_name ?? rows.find((t) => t.opened_by === uid && t.opened_by_name)?.opened_by_name ?? "one rider";

/** A request in the list. All of it can be pressed; what a screen reader calls it is what it is about and its number. */
function Row({ ticket: t }: { ticket: SupportTicket }) {
  const priority = PRIORITY[t.priority] ?? PRIORITY.normal;
  return (
    <li className="relative space-y-1 break-words rounded-md border border-border bg-surface p-4 text-sm hover:bg-surface-muted">
      <p className="flex flex-wrap items-center gap-2">
        <Badge tone={priority.tone}>{priority.label}</Badge>
        {t.emergency && <Badge tone="danger">Emergency</Badge>}
        <Link href={`/support/${t.id}`} className="font-semibold text-primary-strong after:absolute after:inset-0 after:rounded-md">{aboutWhat(t)} <span className="font-normal">{numberOf(t)}</span></Link>
        <Overdue ticket={t} />
        <Badge tone={STATUS_TONE[t.status]} className="ml-auto">{howFar(t)}</Badge>
      </p>
      <p className="line-clamp-2">{firstWords(t)}</p>
      <p className="flex flex-wrap gap-x-3 text-xs text-muted">
        <span>{whoAsked(t)}</span>
        {t.order_id && <span>{orderName(t.order_code, t.order_id)}</span>}
        {t.restaurant_name && <span>{t.restaurant_name}</span>}
        {t.assigned_to ? <span>With {t.assigned_name ?? "somebody of our team"}</span> : !isEnded(t) && <span className="font-semibold text-text">Not taken</span>}
        <span>{t.waiting_since ? `Waits since ${formatWhen(t.waiting_since)}` : isEnded(t) && t.resolved_at ? `Solved ${formatWhen(t.resolved_at)}` : `Asked ${formatWhen(t.created_at)}`}</span>
      </p>
    </li>
  );
}
