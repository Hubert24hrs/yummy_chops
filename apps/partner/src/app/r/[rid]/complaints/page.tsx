"use client";

import { formatWhen, type Complaint } from "@gudmeal/api-client";
import { Badge, Button, Card, EmptyState, ErrorState, Field, Skeleton, Textarea } from "@gudmeal/ui";
import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { use, useId, useState } from "react";
import { useAction } from "@/lib/action";
import { useApi } from "@/lib/api";
import { useComplaints, waitsForShop } from "@/lib/shops";

/** What customers reported about this shop's orders. The shop tells our team what happened, before the team decides. */
export default function ComplaintsPage({ params }: { params: Promise<{ rid: string }> }) {
  const { rid } = use(params);
  const complaints = useComplaints(rid);
  return (
    <div className="max-w-3xl space-y-4">
      <h2 className="font-display text-2xl">Complaints</h2>
      {complaints.isLoading ? <Skeleton className="h-64" /> : !complaints.data ? (
        <ErrorState message={complaints.error?.message ?? "Unavailable"} onRetry={() => complaints.refetch()} />
      ) : complaints.data.length === 0 ? (
        <EmptyState title="No complaints" body="When a customer reports a problem with one of your orders, you can read it here and tell us what happened." />
      ) : complaints.data.map((c) => <ComplaintCard key={c.id} rid={rid} complaint={c} />)}
    </div>
  );
}

function ComplaintCard({ rid, complaint: c }: { rid: string; complaint: Complaint }) {
  return (
    <Card role="article" aria-label={c.order_code ? `${c.category_label}, order ${c.order_code}` : c.category_label} className="space-y-3 p-5 text-sm">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="text-base font-semibold">{c.category_label}</h3>
          <p className="text-muted">{formatWhen(c.created_at)} · {c.reference}</p>
        </div>
        {waitsForShop(c) ? <Badge tone="danger">Waits for your answer</Badge>
          : c.can_reply ? <Badge tone="success">Our team has your answer</Badge> : <Badge>Closed</Badge>}
      </div>
      {c.lines.length > 0 && <ul>{c.lines.map((l, i) => <li key={i} className="break-words font-semibold">{l.quantity}× {l.name}</li>)}</ul>}
      <blockquote className="whitespace-pre-line break-words border-l-4 border-border pl-3">{c.text}</blockquote>
      {c.order_id && (
        <Link href={`/r/${rid}/orders?order=${c.order_id}`} className="inline-flex min-h-11 items-center font-semibold text-primary underline">See order {c.order_code}</Link>
      )}
      {c.can_reply ? <Answer rid={rid} complaint={c} /> : c.shop_response ? (
        <div><p className="font-semibold">Your answer</p><p className="whitespace-pre-line break-words">{c.shop_response.text}</p></div>
      ) : <p className="text-muted">Our team closed it without an answer from you.</p>}
    </Card>
  );
}

/** One answer for each complaint: writing again changes it, for as long as our team is still looking into it. */
function Answer({ rid, complaint: c }: { rid: string; complaint: Complaint }) {
  const api = useApi();
  const qc = useQueryClient();
  const id = useId();
  /** Until somebody types here, it is the answer that our team has: a colleague may have written it on another screen. */
  const [typed, setTyped] = useState<string | null>(null);
  const text = typed ?? c.shop_response?.text ?? "";
  const send = useAction({
    mutationFn: () => api.partner.replyToComplaint(rid, c.id, text.trim()),
    onSuccess: (saved) => {
      qc.setQueryData<Complaint[]>(["complaints", rid], (all) => all?.map((old) => (old.id === saved.id ? saved : old)));
      setTyped(null);
    },
  });
  return (
    <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); send.run(); }}>
      <Field label={c.shop_response ? "Your answer" : "Your answer to our team"} htmlFor={id} hint="Tell our team what happened. The customer does not see this.">
        <Textarea id={id} value={text} maxLength={2000} disabled={send.isPending} onChange={(e) => setTyped(e.target.value)} />
      </Field>
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" className="min-h-11" loading={send.isPending} disabled={!text.trim() || text.trim() === c.shop_response?.text}>
          {c.shop_response ? "Change your answer" : "Send to our team"}
        </Button>
        <span role="status" className="text-muted">
          {c.shop_response && `Sent ${formatWhen(c.shop_response.at)}${c.shop_response.by_name ? ` by ${c.shop_response.by_name}` : ""}`}
        </span>
      </div>
      {send.error && <p role="alert" className="text-danger">{send.error.message}</p>}
    </form>
  );
}
