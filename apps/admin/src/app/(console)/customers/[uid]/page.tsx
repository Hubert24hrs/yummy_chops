"use client";

import { ApiError, formatDateTime, formatDayLabel, formatNaira, formatWhen, lagosDay, type CustomerPage as Customer } from "@gudmeal/api-client";
import { Badge, Button, Card, DataTable, ErrorState, Field, Skeleton, Stat, StatusBadge, Textarea } from "@gudmeal/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Mail, Phone } from "lucide-react";
import Link from "next/link";
import { use, useState } from "react";
import { Dialog, DialogButtons, LONG_LABEL, Refused } from "@/components/dialog";
import { TryingAgain } from "@/components/trying-again";
import { useApi } from "@/lib/api";
import { READ_ONCE } from "@/lib/asking";
import { useCan, useMe } from "@/lib/can";
import { REFUND_STATUS } from "@/lib/refunds";
import { useStep } from "@/lib/step";
import { STATUS_TONE, howFar, numberOf } from "@/lib/tickets";
import { ToldCustomer } from "../../orders/[id]/history";
import { FOUND, isGone, isNobody } from "../found";

const LINK = "inline-flex min-h-11 items-center font-semibold text-primary-strong";
/** "25 Dec 2026", in Lagos. */
const day = (iso: string) => { const d = lagosDay(new Date(iso)); return `${formatDayLabel(d)} ${d.slice(0, 4)}`; };

export default function CustomerPage({ params }: { params: Promise<{ uid: string }> }) {
  const { uid } = use(params);
  const api = useApi();
  const [now, setNow] = useState<string | null>(null); // what was just done here
  const [left, setLeft] = useState(true); // false: only the block was left of this account, and it is lifted
  const found = useQuery({ queryKey: ["customer", uid], queryFn: () => api.admin.customer(uid), enabled: left, ...READ_ONCE });
  const c = found.data;
  if (!c && left) return found.isFetching ? <Skeleton className="h-96" /> : <ErrorState message={found.error?.message ?? "Not found"} onRetry={() => found.refetch()} />;
  const gone = !!c && isGone(c.customer, !!c.blocked);
  const done = (blocked: boolean, page: Customer | null) => {
    setNow(blocked ? "This customer can't order any more." : "The block is lifted.");
    setLeft(page !== null);
  };

  return (
    <div tabIndex={-1} className="space-y-6 outline-none">
      <Link href="/customers" className="inline-flex min-h-11 items-center text-sm font-semibold text-primary-strong">Find a customer</Link>
      <p role="status" className="text-sm font-semibold">{now}{!left && " Nothing else is left of this account."}</p>
      {c && (
        <>
          {found.isError && <TryingAgain what="This customer" />}
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-3">
              <h1 className="min-w-0 break-words font-display text-3xl">{gone ? "Deleted account" : c.customer.name ?? "A customer without a name"}</h1>
              {c.blocked && <Badge tone="danger">{gone ? "Still blocked" : "Blocked"}</Badge>}
            </div>
            <p className="flex flex-wrap items-center gap-x-6 text-sm">
              {c.customer.phone && <a className={LINK} href={`tel:${c.customer.phone}`}><Phone className="mr-1 size-4 shrink-0" aria-hidden="true" /> Call {c.customer.phone}</a>}
              {c.customer.email && <a className={`${LINK} min-w-0 break-all`} href={`mailto:${c.customer.email}`}><Mail className="mr-1 size-4 shrink-0" aria-hidden="true" /> {c.customer.email}</a>}
              {c.customer.since && <span className="text-muted">With us since {day(c.customer.since)}</span>}
            </p>
          </div>
          <Block uid={uid} customer={c} gone={gone} onDone={done} />
          <div className="grid gap-4 sm:grid-cols-3">
            <Stat label="Orders" value={c.counts.orders} />
            <Stat label="Completed" value={c.counts.completed} />
            <Stat label="Called off by them" value={c.counts.called_off_by_customer} />
          </div>
          <Orders orders={c.orders} />
          <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-2">
            <Requests tickets={c.tickets} />
            <Refunds refunds={c.refunds} />
          </div>
          <ToldCustomer notices={c.notices} />
        </>
      )}
    </div>
  );
}

/** Whether they may order, and changing that. */
function Block({ uid, customer: { customer, blocked }, gone, onDone }: { uid: string; customer: Customer; gone: boolean; onDone: (blocked: boolean, page: Customer | null) => void }) {
  const can = useCan();
  const me = useMe();
  const [asking, setAsking] = useState(false);
  const may = can("orders:intervene");
  if (!blocked && !may) return null;
  return (
    <Card className="space-y-3 p-5">
      <h2 className="font-semibold">{blocked ? "Can't place new orders" : "Can place orders"}</h2>
      {blocked && (
        <div className="space-y-1 break-words text-sm">
          <p className="whitespace-pre-line">“{blocked.reason}”</p>
          <p className="text-muted">{blocked.by === me.data?.uid ? "You" : blocked.by_name ?? "Our team"}, {formatDateTime(blocked.at)}</p>
          {gone && <p>The account is gone. The block stayed, so that the same person can&apos;t go on with a new one.</p>}
        </div>
      )}
      {may && <Button variant="outline" className="min-h-11" onClick={() => setAsking(true)}>{blocked ? "Unblock this customer" : "Block this customer"}</Button>}
      {asking && <BlockDialog uid={uid} name={customer.name ?? "this customer"} blocked={!blocked} onClose={() => setAsking(false)} onDone={onDone} />}
    </Card>
  );
}

function BlockDialog({ uid, name, blocked, onDone, onClose }: {
  uid: string; name: string; blocked: boolean; onDone: (blocked: boolean, page: Customer | null) => void; onClose: () => void;
}) {
  const api = useApi();
  const qc = useQueryClient();
  const [reason, setReason] = useState("");
  const save = useStep(async (): Promise<Customer | null> => {
    try {
      const page = await api.admin.blockCustomer(uid, blocked, reason.trim());
      return isNobody(page) ? null : page;
    } catch (error) {
      if (!blocked && error instanceof ApiError && error.status === 404) return null; // so an older server says that nobody is left: the block is lifted
      throw error;
    }
  }, (page) => {
    qc.removeQueries({ queryKey: FOUND }); // the block of one can be the block of others in that list
    if (page) qc.setQueryData(["customer", uid], page);
    else qc.removeQueries({ queryKey: ["customer", uid] }); // it still has the block in it
    onDone(blocked, page);
    onClose();
  });
  return (
    <Dialog title={`${blocked ? "Block" : "Unblock"} ${name}?`} onClose={onClose} footer={
      <DialogButtons onClose={onClose}>
        <Button variant={blocked ? "danger" : "primary"} className={LONG_LABEL} loading={save.busy} disabled={reason.trim().length < 3} onClick={() => save.run()}>
          {blocked ? "Yes, block them" : "Yes, unblock them"}
        </Button>
      </DialogButtons>
    }>
      <div className="space-y-4">
        <p className="text-sm">
          {blocked
            ? "They can't place new orders, also not as a new guest with the same phone number. What is paid already goes on, and they can still write to us."
            : "They can order again. If other accounts with the same phone number or email address are blocked, those blocks are lifted too."}
        </p>
        <Field label="Why?" htmlFor="block-why" hint="At least 3 characters. Only our team reads it.">
          <Textarea id="block-why" value={reason} maxLength={300} disabled={save.busy} onChange={(e) => setReason(e.target.value)} />
        </Field>
        <Refused error={save.error} />
      </div>
    </Dialog>
  );
}

function Orders({ orders }: Pick<Customer, "orders">) {
  const can = useCan();
  return (
    <section aria-label="Last orders" className="space-y-3">
      <h2 className="font-semibold">Last orders</h2>
      <DataTable rows={orders} rowKey={(o) => o.id} empty="No orders yet" columns={[
        { key: "code", header: "Order", render: (o) => (can("orders:read_all") ? <Link className={LINK} href={`/orders/${o.id}`}>#{o.code}</Link> : <span className="font-semibold">#{o.code}</span>) },
        { key: "when", header: "Placed", render: (o) => formatDateTime(o.created_at) },
        { key: "shop", header: "From", render: (o) => o.shop },
        { key: "total", header: "Total", render: (o) => formatNaira(o.total_kobo), className: "tabular-nums" },
        { key: "status", header: "Status", render: (o) => <StatusBadge status={o.status} /> },
      ]} />
    </section>
  );
}

function Requests({ tickets }: Pick<Customer, "tickets">) {
  const can = useCan();
  return (
    <Card className="p-5">
      <h2 className="mb-3 font-semibold">What they asked us</h2>
      {tickets.length === 0 ? <p className="text-sm text-muted">Nothing yet.</p> : (
        <ul className="space-y-3 text-sm">
          {tickets.map((t) => (
            <li key={t.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 break-words">
              {can("support:manage") ? <Link className={LINK} href={`/support/${t.id}`}>{t.category_label}</Link> : <strong>{t.category_label}</strong>}
              <span className="text-muted">{numberOf(t)}, {formatWhen(t.created_at)}</span>
              <Badge tone={STATUS_TONE[t.status]}>{howFar(t)}</Badge>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function Refunds({ refunds }: Pick<Customer, "refunds">) {
  const can = useCan();
  return (
    <Card className="p-5">
      <h2 className="mb-3 font-semibold">Money back</h2>
      {refunds.length === 0 ? <p className="text-sm text-muted">Nothing yet.</p> : (
        <ul className="space-y-3 text-sm">
          {refunds.map((r) => {
            const order = r.order_code ? `#${r.order_code}` : r.order_id?.slice(0, 8);
            return (
              <li key={r.id} className="space-y-1 break-words">
                <p className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <strong className="tabular-nums">{formatNaira(r.amount_kobo)}</strong>
                  <Badge tone={REFUND_STATUS[r.status]?.tone}>{REFUND_STATUS[r.status]?.label ?? r.status.replaceAll("_", " ")}</Badge>
                  <span className="text-muted">{formatWhen(r.created_at)}</span>
                </p>
                <p>
                  {r.reason_label ?? r.reason}
                  {order && <>, {can("orders:read_all") ? <Link className={LINK} href={`/orders/${r.order_id}`}>order {order}</Link> : `order ${order}`}</>}
                </p>
              </li>
            );
          })}
        </ul>
      )}
    </Card>
  );
}
