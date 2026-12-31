"use client";

import { formatDateTime, type Restaurant } from "@gudmeal/api-client";
import { Badge, DataTable, ErrorState, Skeleton } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { orDash, percent } from "@/components/figure";
import { useSortBy, type Way } from "@/components/sort-by";
import { useApi } from "@/lib/api";
import { SAYS_SO } from "@/lib/asking";
import { Commission } from "./commission";
import { ShopStatus, ShopStep, TakesOrders, shopName } from "./shop-status";

const WAYS: [Way<Restaurant>, ...Way<Restaurant>[]] = [
  { label: "Name", of: shopName },
  { label: "Lowest score first", of: (r) => r.reliability?.score },
  { label: "Fewest orders taken first", of: (r) => r.reliability?.acceptance_rate },
  { label: "Most often late first", of: (r) => r.reliability?.late_rate, down: true },
  { label: "Most mistakes first", of: (r) => r.reliability?.correct_rate },
  { label: "Most complaints first", of: (r) => r.reliability?.complaints, down: true },
  { label: "Lowest rating first", of: (r) => (r.rating_count ? r.rating : null) },
];

export default function RestaurantsPage() {
  const api = useApi();
  const list = useQuery({ queryKey: ["admin-restaurants"], queryFn: () => api.admin.restaurants(), ...SAYS_SO });
  const businesses = useQuery({ queryKey: ["admin-restaurants", "businesses"], queryFn: () => api.admin.businesses(), ...SAYS_SO });
  const { sorted, sortBy } = useSortBy(list.data ?? [], WAYS);
  return (
    <div tabIndex={-1} className="space-y-4 outline-none">
      <h1 className="font-display text-3xl">Restaurants and shops</h1>
      <p className="text-sm text-muted">The score and the figures next to it are worked out every night. A shop&apos;s own page shows how it is doing now.</p>
      {list.isError && <ErrorState message={list.error.message} onRetry={() => list.refetch()} />}
      {list.isPending && <Skeleton className="h-96" />}
      {list.data && (
        <>
          {sortBy}
          <DataTable rows={sorted} rowKey={(r) => r.id} empty="No shops yet" columns={[
            { key: "name", header: "Shop", render: (r) => (
              <div className="min-w-36">
                <Link href={`/restaurants/${r.id}`} aria-label={shopName(r)} className="inline-flex min-h-11 items-center font-semibold text-primary-strong">{r.name}</Link>
                {r.branch_name && <p className="text-xs text-muted">{r.branch_name} branch</p>}
                <p className="text-xs text-muted">{r.area}</p>
                {r.business_id && <p className="font-mono text-xs text-muted">{r.business_id}</p>}
              </div>
            ) },
            { key: "status", header: "Status", render: (r) => (
              <div className="flex flex-col items-start gap-1"><ShopStatus status={r.status} />{r.status === "active" && <TakesOrders shop={r} />}</div>
            ) },
            { key: "score", header: "Score", render: (r) => r.reliability?.score ?? <span className="text-xs text-muted">{r.reliability ? "Not enough orders yet" : "No data yet"}</span> },
            { key: "taken", header: "Orders taken", className: "tabular-nums", render: (r) => orDash(percent(r.reliability?.acceptance_rate)) },
            { key: "late", header: "Late orders", className: "tabular-nums", render: (r) => orDash(percent(r.reliability?.late_rate)) },
            { key: "correct", header: "No mistakes", className: "tabular-nums", render: (r) => orDash(percent(r.reliability?.correct_rate)) },
            { key: "complaints", header: "Complaints", className: "tabular-nums", render: (r) => orDash(r.reliability?.complaints) },
            { key: "rating", header: "Rating", render: (r) => orDash(r.rating_count ? `${r.rating.toFixed(1)} (${r.rating_count})` : null) },
            { key: "commission", header: "Commission", render: (r) => <Commission shop={r} /> },
            { key: "actions", header: "", pinned: true, render: (r) => <ShopStep id={r.id} name={shopName(r)} status={r.status} /> },
          ]} />
        </>
      )}

      {/* Businesses (docs/adr/0028-business-branches-and-split-payments.md): one ID, its branches, one bank account. */}
      <h2 className="pt-4 font-display text-2xl">Businesses</h2>
      {businesses.isError && <ErrorState message={businesses.error.message} onRetry={() => businesses.refetch()} />}
      {businesses.isPending && <Skeleton className="h-40" />}
      {businesses.data && (
        <DataTable rows={businesses.data} rowKey={(b) => b.id} empty="No businesses yet" columns={[
          { key: "id", header: "Business ID", render: (b) => <span className="font-mono text-sm font-semibold">{b.id}</span> },
          { key: "name", header: "Name", render: (b) => <span>{b.name}<span className="block text-xs text-muted">{[b.phone, b.email].filter(Boolean).join(" · ")}</span></span> },
          { key: "branches", header: "Branches", render: (b) => (
            <span>{b.branches.length}<span className="block text-xs text-muted">
              {b.branches.filter((br) => br.status === "active" && br.is_accepting_orders).length} taking orders</span></span>
          ) },
          { key: "bank", header: "Split payments", render: (b) => (b.bank_connected
            ? <span><Badge tone="success">Bank connected</Badge><span className="block text-xs text-muted">{b.settlement_bank_name} · ending {b.settlement_account_last4}</span></span>
            : <Badge tone="warning">Weekly payouts</Badge>) },
          { key: "created", header: "Since", render: (b) => formatDateTime(b.created_at) },
        ]} />
      )}
    </div>
  );
}
