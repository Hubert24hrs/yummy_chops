"use client";

import { formatDateTime, formatNaira, ORDER_STATUS, type OrderStatus } from "@gudmeal/api-client";
import { Button, DataTable, ErrorState, Input, Select, Skeleton, StatusBadge } from "@gudmeal/ui";
import { useInfiniteQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { TryingAgain } from "@/components/trying-again";
import { useApi } from "@/lib/api";
import { CHANNEL } from "@/lib/words";

/** The server sends so many at once. */
const MOST = 200;

export default function OrdersPage() {
  return <Suspense><Orders /></Suspense>;
}

function Orders() {
  const api = useApi();
  const router = useRouter();
  const status = (useSearchParams().get("status") ?? "") as OrderStatus | "";
  const [typed, setTyped] = useState("");
  const [code, setCode] = useState(""); // what was typed when "Search" was pressed
  const orders = useInfiniteQuery({
    queryKey: ["admin-orders", code ? { code } : { status }],
    // An order is looked for among all of them, whatever its status.
    queryFn: ({ pageParam: before }) => (code ? api.admin.orders(undefined, { code }) : before ? api.admin.orders(status || undefined, { before }) : api.admin.orders(status || undefined)),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => (!code && last.length >= MOST ? last.at(-1)?.created_at : undefined),
    refetchInterval: ({ state }) => ((state.data?.pages.length ?? 1) > 1 ? 60_000 : 10_000), // every page is read again
  });
  const rows = orders.data?.pages.flat() ?? [];
  const search = (what: string) => { setTyped(what); setCode(what.replace(/[\s#]/g, "")); }; // the pages write a code as #AB12CD
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="font-display text-3xl">Orders</h1>
        <label className="flex items-center gap-2 text-sm">Status
          <span className="w-56">
            <Select value={status} onChange={(e) => { search(""); router.replace(e.target.value ? `/orders?status=${e.target.value}` : "/orders"); }}>
              <option value="">All</option>
              {Object.entries(ORDER_STATUS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
            </Select>
          </span>
        </label>
      </div>
      <form role="search" className="space-y-1.5" onSubmit={(e) => { e.preventDefault(); search(typed); }}>
        <label htmlFor="find-order" className="text-sm font-semibold">Find an order</label>
        <div className="flex flex-wrap gap-2">
          <div className="w-72 max-w-full">
            <Input id="find-order" type="search" autoComplete="off" maxLength={80} aria-describedby="find-order-by" value={typed} onChange={(e) => setTyped(e.target.value)} />
          </div>
          <Button type="submit" variant="outline" className="min-h-11" disabled={!typed.trim()}>Search</Button>
          {code && <Button variant="ghost" className="min-h-11" onClick={() => search("")}>Back to the list</Button>}
        </div>
        <p id="find-order-by" className="text-xs text-muted">Its code, or the tracking number of a package. It is found whatever its status.</p>
      </form>
      {orders.isError && orders.data && <TryingAgain what="This list" />}
      {!orders.data ? (
        orders.isFetching ? <Skeleton className="h-96" /> : <ErrorState message={orders.error?.message ?? "Unavailable"} onRetry={() => orders.refetch()} />
      ) : (
        <DataTable rows={rows} rowKey={(o) => o.id} empty={code ? `No order with the code ${code}` : "No orders"} onRowClick={(o) => router.push(`/orders/${o.id}`)} columns={[
          { key: "code", header: "Order", render: (o) => (
            <Link href={`/orders/${o.id}`} onClick={(e) => e.stopPropagation()} className="inline-flex min-h-11 items-center font-semibold text-primary-strong">#{o.short_code}</Link>
          ) },
          { key: "when", header: "Placed", render: (o) => formatDateTime(o.created_at) },
          { key: "from", header: "From", render: (o) => o.restaurant_name },
          { key: "customer", header: "Customer", render: (o) => o.customer_name ?? <span className="text-muted">No name</span> },
          { key: "channel", header: "Channel", render: (o) => CHANNEL[o.channel] ?? o.channel },
          { key: "total", header: "Total", render: (o) => formatNaira(o.breakdown.total_kobo), className: "tabular-nums" },
          { key: "status", header: "Status", render: (o) => <StatusBadge status={o.status} /> },
        ]} />
      )}
      {!code && rows.length >= MOST && <p className="text-sm text-muted">{orders.hasNextPage ? `These are the newest ${rows.length}.` : "There are no older ones."}</p>}
      {orders.hasNextPage && (
        <Button variant="outline" className="min-h-11" loading={orders.isFetchingNextPage} onClick={() => orders.fetchNextPage()}>Show older orders</Button>
      )}
    </div>
  );
}
