"use client";

import { formatWhen, type MyTicket, type SupportContacts } from "@gudmeal/api-client";
import { Badge, Button, EmptyState, ErrorState, Field, Select, Skeleton, Textarea } from "@gudmeal/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Mail, MessageCircle, Phone, Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { use, useState } from "react";
import { Dialog } from "@/components/dialog";
import { useAction } from "@/lib/action";
import { useApi } from "@/lib/api";

/** What a shop asks us about, in the words that our team and its answers use. */
const ABOUT = [["payment", "Pay and payouts"], ["rider", "A rider"], ["account", "My account"], ["other", "Something else"]] as const;

/** What this person asked our team for their shops. E-mails about our answers lead here, so the address stays as it is. */
export default function HelpPage({ params }: { params: Promise<{ rid: string }> }) {
  const { rid } = use(params);
  const api = useApi();
  const requests = useQuery({ queryKey: ["requests"], queryFn: () => api.support.mine("shop"), refetchInterval: 60_000 });
  const [asking, setAsking] = useState(false);
  const ask = <Button className="min-h-11" onClick={() => setAsking(true)}><Plus className="size-4" aria-hidden="true" /> Ask our team</Button>;
  return (
    <div className="max-w-3xl space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="font-display text-2xl">Help</h2>
        {!!requests.data?.length && ask}
      </div>
      {requests.isLoading ? <Skeleton className="h-64" /> : !requests.data ? (
        <ErrorState message={requests.error?.message ?? "Unavailable"} onRetry={() => requests.refetch()} />
      ) : requests.data.length === 0 ? (
        <EmptyState title="How can we help?" body="Ask us about your payouts, a rider or your account. Our answers show up here." action={ask} />
      ) : (
        <ul className="divide-y divide-border rounded-lg border border-border bg-surface">
          {requests.data.map((t) => <li key={t.id}><Request rid={rid} ticket={t} /></li>)}
        </ul>
      )}
      <Contacts />
      {asking && <NewRequest rid={rid} onClose={() => setAsking(false)} />}
    </div>
  );
}

function Request({ rid, ticket: t }: { rid: string; ticket: MyTicket }) {
  const last = t.messages?.at(-1);
  return (
    <Link href={`/r/${rid}/help/${t.id}`} className="block space-y-1 p-4 text-sm hover:bg-surface-muted">
      <span className="flex flex-wrap items-start justify-between gap-2">
        <span className="font-semibold">{t.category_label ?? t.category}{t.order_code && ` · order ${t.order_code}`}</span>
        <Badge tone={t.can?.reply === false ? "neutral" : "info"}>{t.status_label ?? t.status}</Badge>
      </span>
      <span className="line-clamp-2 break-words">{last ? `${last.from === "team" ? "Yummy Chops" : "You"}: ${last.text}` : t.description}</span>
      <span className="block text-xs text-muted">{[t.reference, t.restaurant_name, formatWhen(t.updated_at)].filter(Boolean).join(" · ")}</span>
    </Link>
  );
}

/** For what can't wait for an answer here. Only what our team has set up: a number that is not there yet has no line. */
function Contacts() {
  const api = useApi();
  const config = useQuery({ queryKey: ["public-config"], queryFn: () => api.catalog.publicConfig() });
  const { whatsapp = "", phone = "", email = "", hours } = (config.data?.support ?? {}) as Partial<SupportContacts>;
  const ways = [
    { name: "WhatsApp", value: whatsapp, icon: MessageCircle, href: `https://wa.me/${whatsapp.replace(/\D/g, "")}`, target: "_blank" }, // the bell stays open here
    { name: "Call us", value: phone, icon: Phone, href: `tel:${phone.replace(/\s/g, "")}` },
    { name: "Email", value: email, icon: Mail, href: `mailto:${email}` },
  ].filter((way) => way.value);
  if (!ways.length) return null;
  return (
    <section aria-label="Other ways to reach us" className="space-y-2 text-sm">
      <h3 className="font-semibold">Other ways to reach us</h3>
      <ul className="divide-y divide-border rounded-lg border border-border bg-surface">
        {ways.map(({ name, value, icon: Icon, href, target }) => (
          <li key={name}>
            <a href={href} target={target} rel="noreferrer" className="flex min-h-11 items-center gap-3 px-4 py-2 hover:bg-surface-muted">
              <Icon className="size-4 shrink-0 text-muted" aria-hidden="true" />
              <span className="min-w-0 break-words"><strong>{name}</strong> {value}</span>
            </a>
          </li>
        ))}
      </ul>
      {hours && <p className="text-muted">{hours}</p>}
    </section>
  );
}

function NewRequest({ rid, onClose }: { rid: string; onClose: () => void }) {
  const api = useApi();
  const qc = useQueryClient();
  const router = useRouter();
  const orders = useQuery({ queryKey: ["latest-orders", rid], queryFn: () => api.partner.orders(rid) });
  const [category, setCategory] = useState<string>(ABOUT[0][0]);
  const [order, setOrder] = useState("");
  const [description, setDescription] = useState("");
  const send = useAction({
    mutationFn: () => api.support.open({ role: "shop", restaurant_id: rid, category, description: description.trim(), order_id: order || undefined }),
    onSuccess: (ticket) => {
      qc.setQueryData(["request", ticket.id], ticket);
      void qc.invalidateQueries({ queryKey: ["requests"] });
      router.push(`/r/${rid}/help/${ticket.id}`);
    },
  });
  // Once it is sent the page of the request opens: until then the button must not send it again.
  const busy = send.isPending || send.isSuccess;
  return (
    <Dialog onClose={onClose} title="Ask our team" footer={
      <div className="flex justify-end gap-2">
        <Button variant="ghost" className="min-h-11" onClick={onClose}>Cancel</Button>
        <Button type="submit" form="ask" className="min-h-11" loading={busy} disabled={!description.trim()}>Send</Button>
      </div>
    }>
      <form id="ask" className="space-y-4" onSubmit={(e) => { e.preventDefault(); if (!busy) send.run(); }}>
        <Field label="What is it about?" htmlFor="about">
          <Select id="about" value={category} onChange={(e) => setCategory(e.target.value)}>{ABOUT.map(([id, text]) => <option key={id} value={id}>{text}</option>)}</Select>
        </Field>
        <Field label="Which order?" htmlFor="which" hint={orders.error ? orders.error.message : "Leave it if it is not about one order"}>
          <Select id="which" value={order} onChange={(e) => setOrder(e.target.value)}>
            <option value="">No order</option>
            {orders.data?.slice(0, 50).map((o) => <option key={o.id} value={o.id}>{o.short_code} · {formatWhen(o.created_at)}</option>)}
          </Select>
        </Field>
        <Field label="What happened?" htmlFor="what" hint="You can add photos after sending it">
          <Textarea id="what" value={description} maxLength={2000} onChange={(e) => setDescription(e.target.value)} />
        </Field>
        {send.error && <p role="alert" className="text-sm text-danger">{send.error.message}</p>}
      </form>
    </Dialog>
  );
}
