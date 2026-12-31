"use client";

import type { CustomerRow } from "@gudmeal/api-client";
import { Badge, Button, EmptyState, ErrorState, Input, Skeleton } from "@gudmeal/ui";
import { skipToken, useQuery, useQueryClient } from "@tanstack/react-query";
import { Phone } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useApi } from "@/lib/api";
import { useStep } from "@/lib/step";
import { FOUND, day, isGone, type Found } from "./found";

/** The server sends no more than this, and does not say when there are more. */
const MOST = 20;

/** Somebody writes or calls: who are they? What is typed here is a person's name or number, so it goes to the server in the
 * body of a request, and into no address. The server counts the searches: none is made without a press. */
export default function CustomersPage() {
  const api = useApi();
  const qc = useQueryClient();
  const last = useQuery<Found>({ queryKey: FOUND, queryFn: skipToken }).data;
  const [typed, setTyped] = useState(last?.q ?? "");
  const search = useStep(async (q: string): Promise<Found> => ({ q, rows: await api.admin.searchCustomers(q) }), (answer) => qc.setQueryData(FOUND, answer));
  const wanted = typed.trim();
  const look = () => { if (wanted.length > 1) search.run(wanted); };
  const found = search.busy || search.error ? undefined : last;

  return (
    <div className="space-y-6">
      <h1 className="font-display text-3xl">Customers</h1>
      <form role="search" className="space-y-1.5" onSubmit={(e) => { e.preventDefault(); look(); }}>
        <label htmlFor="find-customer" className="text-sm font-semibold">Find a customer</label>
        <div className="flex flex-wrap gap-2">
          <div className="w-80 max-w-full">
            <Input id="find-customer" type="search" autoComplete="off" maxLength={120} aria-describedby="find-customer-by" value={typed} onChange={(e) => setTyped(e.target.value)} />
          </div>
          <Button type="submit" className="min-h-11" loading={search.busy} disabled={wanted.length < 2}>Search</Button>
        </div>
        <p id="find-customer-by" className="text-xs text-muted">Phone number, email address, order code or name. At least 2 letters or numbers.</p>
      </form>
      {search.busy && <Skeleton className="h-40" />}
      {search.error && <ErrorState message={search.error.message} onRetry={look} />}
      <div role="status">
        {found && (found.rows.length > 0 ? (
          <p className="text-sm font-semibold">Found {found.rows.length === 1 ? "1 customer" : `${found.rows.length} customers`} for “{found.q}”</p>
        ) : (
          <EmptyState title={`Nobody found for “${found.q}”`} body="Please check what you typed. Not everybody told us their name: a phone number or the code of an order finds them too." />
        ))}
      </div>
      {found && found.rows.length > 0 && <ul aria-label="Who was found" className="space-y-3">{found.rows.map((c) => <Row key={c.uid} customer={c} />)}</ul>}
      {found && found.rows.length >= MOST && <p className="text-sm text-muted">These are the first {MOST}. There may be more: type more of the name, or a number.</p>}
    </div>
  );
}

/** Somebody who was found. All of it can be pressed, and their number calls them; what a screen reader calls it is the name. */
function Row({ customer: c }: { customer: CustomerRow }) {
  const gone = isGone(c, c.blocked);
  return (
    <li className="relative space-y-1 break-words rounded-md border border-border bg-surface p-4 text-sm hover:bg-surface-muted">
      <p className="flex flex-wrap items-center gap-2">
        <Link href={`/customers/${c.uid}`} className="font-semibold text-primary-strong after:absolute after:inset-0 after:rounded-md">
          {gone ? "Deleted account, still blocked" : c.name ?? "A customer without a name"}
        </Link>
        {c.blocked && !gone && <Badge tone="danger">Blocked</Badge>}
      </p>
      {(c.phone || c.email || c.since) && (
        <p className="flex flex-wrap items-center gap-x-4">
          {c.phone && (
            <a href={`tel:${c.phone}`} className="relative z-10 inline-flex min-h-11 items-center gap-1 font-semibold tabular-nums text-primary-strong">
              <Phone className="size-4 shrink-0" aria-hidden="true" /> Call {c.phone}
            </a>
          )}
          {c.email && <span className="min-w-0 break-all">{c.email}</span>}
          {c.since && <span className="text-muted">With us since {day(c.since)}</span>}
        </p>
      )}
    </li>
  );
}
