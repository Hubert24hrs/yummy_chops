"use client";

import { formatWhen, type AlertPriority, type WatchAlert } from "@gudmeal/api-client";
import { Badge, Button, Card, ErrorState, Field, Input, Select, Skeleton, Textarea, cn } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { Phone } from "lucide-react";
import Link from "next/link";
import { useId, useState } from "react";
import { Dialog, DialogButtons, Refused } from "@/components/dialog";
import { useApi } from "@/lib/api";
import { KEEPS_ASKING } from "@/lib/asking";
import { useCan } from "@/lib/can";
import { useReadAgain, useStep } from "@/lib/step";
import { PRIORITY } from "@/lib/tickets";

const EVERY_MS = 10_000;
const FIRST = 6;

/** Where an alert that is not about the steps of one order is dealt with. */
const PLACES: Record<string, [href: string, name: string]> = {
  requests_waiting: ["/support?show=senior", "Support"],
  refund_waiting: ["/refunds", "Refunds"], payment_check: ["/payments?status=flagged", "Payments"], chargeback: ["/payments", "Payments"],
  books_differ: ["/checks", "Checks"],
};

/** "21 min", "1 h 5 min", "3 days". */
export function howLong(minutes: number): string {
  if (minutes < 60) return `${minutes} min`;
  if (minutes < 48 * 60) return `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
  return `${Math.floor(minutes / (24 * 60))} days`;
}

/** What needs a person now, the most urgent first (ADR-0040): the same list for the banner on every page and for the
 * overview. Also while the tab is in the background: that is when the sound matters most. */
export function useAlerts() {
  const api = useApi();
  const can = useCan();
  const allowed = can("support:manage") || can("payments:read");
  const list = useQuery({ queryKey: ["alerts"], queryFn: () => api.admin.alerts(), enabled: allowed, refetchInterval: EVERY_MS, ...KEEPS_ASKING });
  return { ...list, allowed };
}

/** What stands above every page is one or two lines on a phone, with all of the rest behind this. */
export function ShowRest({ open, about, onToggle }: { open: boolean; about: string; onToggle: () => void }) {
  return (
    <button type="button" aria-expanded={open} onClick={onToggle} className="-my-2.5 min-h-11 shrink-0 px-2 text-sm font-semibold underline sm:hidden">
      {open ? "Hide" : "Show"}<span className="sr-only">: {about}</span>
    </button>
  );
}

/** `short`: with `ShowRest`, for the banner. */
export function AlertCard({ alert, short = false }: { alert: WatchAlert; short?: boolean }) {
  const api = useApi();
  const can = useCan();
  const readAgain = useReadAgain();
  const id = useId();
  const [shown, setShown] = useState(false);
  const [solving, setSolving] = useState(false);
  const [note, setNote] = useState("");
  const update = useStep(
    (body: { status: "in_progress" | "resolved"; note?: string }) => api.admin.updateAlert(alert.id, body),
    () => { setSolving(false); setNote(""); return readAgain(); },
  );
  const closed = alert.status === "resolved";
  const priority = PRIORITY[alert.priority] ?? PRIORITY.normal;
  const place = PLACES[alert.rule];
  const notes = alert.notes ?? [];
  return (
    <article aria-label={alert.title} className="break-words rounded-md border border-border bg-surface p-3 text-sm">
      <div className="flex items-start gap-2">
        <p className="flex min-w-0 flex-1 flex-wrap items-center gap-x-2 gap-y-1">
          {closed ? <Badge tone="success">Solved</Badge> : <Badge tone={priority.tone}>{priority.label}</Badge>}
          <strong className="min-w-0">{alert.title}</strong>
          <span className="ml-auto text-xs text-muted">
            {closed ? formatWhen(alert.created_at) : alert.minutes < 1 ? "Just now" : `For ${howLong(alert.minutes)}`}
          </span>
        </p>
        {short && <ShowRest open={shown} about={alert.title} onToggle={() => setShown(!shown)} />}
      </div>
      <div className={cn("mt-2 space-y-2", short && !shown && "max-sm:hidden")}>
        <p className="whitespace-pre-line">{alert.text}</p>
        <p className="flex flex-wrap items-center gap-x-4 font-semibold text-primary-strong">
          {alert.order_id && <Link href={`/orders/${alert.order_id}`} className="inline-flex min-h-11 items-center">Order {alert.order_code ? `#${alert.order_code}` : "page"}</Link>}
          {place && <Link href={place[0]} className="inline-flex min-h-11 items-center">{place[1]}</Link>}
          {alert.shop && can("restaurants:manage") && <Link href={`/restaurants/${alert.shop.id}`} className="inline-flex min-h-11 items-center">About {alert.shop.name}</Link>}
          {alert.rider && can("riders:manage") && <Link href={`/riders/${alert.rider.id}`} className="inline-flex min-h-11 items-center">About {alert.rider.name}</Link>}
          {[alert.shop, alert.rider].map((who) => who?.phone && (
            <a key={who.id} href={`tel:${who.phone}`} className="inline-flex min-h-11 max-w-full items-center gap-1">
              <Phone className="size-4 shrink-0" aria-hidden="true" /> <span className="min-w-0">Call {who.name}</span>
            </a>
          ))}
        </p>
        {alert.status === "in_progress" && <p className="font-semibold">{alert.assigned_name ?? "Somebody"} is on it</p>}
        {notes.length > 0 ? (
          <ul className="space-y-1 text-xs text-muted">
            {notes.map((n, i) => <li key={i}>{formatWhen(n.at)}{n.by === "watch" ? "" : `, ${n.by}`}: {n.text}</li>)}
          </ul>
        ) : closed && alert.resolution && <p className="text-xs text-muted">{alert.resolution}</p>}
        {!closed && (solving ? (
          <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); update.run({ status: "resolved", note: note.trim() || undefined }); }}>
            <Field label="What did you do? (optional)" htmlFor={id} hint="The team reads this later.">
              <Textarea id={id} value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
            </Field>
            <div className="flex flex-wrap gap-2">
              <Button type="submit" className="min-h-11" loading={update.busy}>It is solved</Button>
              <Button variant="ghost" className="min-h-11" disabled={update.busy} onClick={() => setSolving(false)}>Not yet</Button>
            </div>
          </form>
        ) : (
          <div className="flex flex-wrap gap-2">
            {alert.status !== "in_progress" && (
              <Button variant="secondary" className="min-h-11" loading={update.busy} onClick={() => update.run({ status: "in_progress" })}>I&apos;m on it</Button>
            )}
            <Button variant="outline" className="min-h-11" disabled={update.busy} onClick={() => setSolving(true)}>Solved</Button>
          </div>
        ))}
        {update.error && <p role="alert" className="font-semibold text-danger">{update.error.message}</p>}
      </div>
    </article>
  );
}

/** Everything that needs a person now, for the overview. */
export function OpenAlerts() {
  const can = useCan();
  const alerts = useAlerts();
  const [all, setAll] = useState(false);
  const [opening, setOpening] = useState(false);
  const [opened, setOpened] = useState<{ id: string; title: string } | null>(null);
  if (!alerts.allowed) return null;
  // The one that somebody opened here a moment ago is not urgent perhaps, but they want to see that it is there.
  const items = [...(alerts.data?.items ?? [])].sort((a, b) => Number(b.id === opened?.id) - Number(a.id === opened?.id));
  return (
    <Card className="space-y-3 p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-semibold">Open alerts</h2>
        {can("support:manage") && <Button variant="outline" className="min-h-11" onClick={() => setOpening(true)}>Open an incident</Button>}
      </div>
      {opened && <p role="status" className="break-words text-sm font-semibold">The whole team sees your incident now: {opened.title}</p>}
      {alerts.isLoading ? <Skeleton className="h-40" />
        : !alerts.data ? <ErrorState message={alerts.error?.message ?? "Unavailable"} onRetry={() => alerts.refetch()} />
          : items.length === 0 && <p className="text-sm text-muted">Nothing needs anybody right now.</p>}
      {(all ? items : items.slice(0, FIRST)).map((a) => <AlertCard key={a.id} alert={a} />)}
      {!all && items.length > FIRST && <Button variant="ghost" className="min-h-11" onClick={() => setAll(true)}>Show all {items.length}</Button>}
      {opening && <IncidentDialog onOpened={setOpened} onClose={() => setOpening(false)} />}
    </Card>
  );
}

/** An alert opened by a person, for what the watch can't see: a flooded road, a shop on fire. `onOpened`: the team has it. */
export function IncidentDialog({ order, onOpened, onClose }: {
  order?: { id: string; short_code: string }; onOpened: (incident: { id: string; title: string }) => void; onClose: () => void;
}) {
  const api = useApi();
  const readAgain = useReadAgain();
  const id = useId();
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [priority, setPriority] = useState<AlertPriority>("normal");
  const open = useStep(
    () => api.admin.openIncident({ title: title.trim(), description: text.trim(), priority, order_id: order?.id }),
    (incident) => { onOpened({ id: incident.id, title: title.trim() }); onClose(); return readAgain(); },
  );
  return (
    <Dialog onClose={onClose} title={order ? `Open an incident about #${order.short_code}` : "Open an incident"} footer={
      <DialogButtons onClose={onClose}>
        <Button className="min-h-11" loading={open.busy} disabled={title.trim().length < 3 || text.trim().length < 3} onClick={() => open.run()}>Tell the team</Button>
      </DialogButtons>
    }>
      <div className="space-y-4">
        <p className="text-sm text-muted">
          The whole team sees it among the alerts until somebody solves it.{order ? "" : " Is it about one order? Open it on the page of that order."}
        </p>
        <Field label="What is wrong?" htmlFor={`${id}-title`}>
          <Input id={`${id}-title`} value={title} maxLength={120} placeholder="For example: Admiralty Way is flooded" onChange={(e) => setTitle(e.target.value)} />
        </Field>
        <Field label="What should the team know or do?" htmlFor={`${id}-text`}>
          <Textarea id={`${id}-text`} value={text} maxLength={1500} onChange={(e) => setText(e.target.value)} />
        </Field>
        <Field label="How urgent is it?" htmlFor={`${id}-priority`} hint="High and urgent ones ring on every page of the Command Centre.">
          <Select id={`${id}-priority`} value={priority} onChange={(e) => setPriority(e.target.value as AlertPriority)}>
            {(["normal", "high", "urgent"] as const).map((p) => <option key={p} value={p}>{PRIORITY[p].label}</option>)}
          </Select>
        </Field>
        <Refused error={open.error} />
      </div>
    </Dialog>
  );
}
