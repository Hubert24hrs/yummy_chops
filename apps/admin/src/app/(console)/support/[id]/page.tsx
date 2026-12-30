"use client";

import { formatNaira, formatWhen, type SupportTicket } from "@gudmeal/api-client";
import { Badge, Button, Card, ErrorState, Field, Select, Skeleton, Textarea, cn } from "@gudmeal/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { use, useState, type ReactNode } from "react";
import { AlertCard } from "@/components/alerts";
import { CantOpen } from "@/components/cant-open";
import { Dialog, DialogButtons, LONG_LABEL, Refused } from "@/components/dialog";
import { PrivateFile } from "@/components/private-file";
import { RefundDialog } from "@/components/refund-dialog";
import { RefundList } from "@/components/refund-list";
import { TryingAgain } from "@/components/trying-again";
import { useApi } from "@/lib/api";
import { SAYS_SO } from "@/lib/asking";
import { useCan, useMe } from "@/lib/can";
import { REFUND_STATUS } from "@/lib/refunds";
import { useReadAgain, useStep } from "@/lib/step";
import { PRIORITY, STATUS_TONE, aboutWhat, asAlert, firstWords, howFar, isEnded, numberOf, whoAsked } from "@/lib/tickets";
import { usePageName } from "@/lib/title";
import { Overdue } from "../overdue";

type Change = Parameters<ReturnType<typeof useApi>["admin"]["resolveTicket"]>[1];
type Step = ReturnType<typeof useChange>;

/** The reason of a refund that goes with what a request is about. It is where the form starts; it can be changed there. */
const REASON: Record<string, string> = {
  missing_item: "missing_item", wrong_order: "wrong_item", substitution: "wrong_item", quality: "quality", damaged: "damaged",
  late_delivery: "late_delivery", not_received: "not_delivered",
};

/** A change to this request. What comes back is the request as it is now, and what else shows it, the order or the money is
 * read again. That also after a "no": the refund may have been asked for before it went wrong. */
function useChange(id: string, done?: () => void) {
  const api = useApi();
  const qc = useQueryClient();
  const readAgain = useReadAgain();
  return useStep(
    (change: Change) => api.admin.resolveTicket(id, change),
    async (ticket) => { qc.setQueryData(["tickets", "one", id], ticket); await readAgain(); done?.(); },
    () => void readAgain(),
  );
}

export default function TicketPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const api = useApi();
  const found = useQuery({ queryKey: ["tickets", "one", id], queryFn: () => api.admin.ticket(id), refetchInterval: 20_000, ...SAYS_SO });
  const t = found.data;
  usePageName(t && (t.category === "operations" ? asAlert(t).title : t.reference ? `Request ${t.reference}` : "A request"));
  if (!t) return found.isFetching ? <Skeleton className="h-96" /> : <CantOpen what="request" error={found.error} list={["/support", "All requests"]} onRetry={() => found.refetch()} />;
  return (
    <div tabIndex={-1} className="space-y-6 outline-none">
      {found.isError && <TryingAgain what="This request" />}
      <Link href="/support" className="inline-flex min-h-11 items-center text-sm font-semibold text-primary-strong">All requests</Link>
      {t.category === "operations" ? <AlertCard alert={asAlert(t)} /> : <Request ticket={t} />}
    </div>
  );
}

function Request({ ticket: t }: { ticket: SupportTicket }) {
  const [answered, setAnswered] = useState(false); // by the last step that somebody made here
  const priority = PRIORITY[t.priority] ?? PRIORITY.normal;
  return (
    <>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="font-display text-3xl">{aboutWhat(t)}</h1>
        <span className="font-semibold tabular-nums text-muted">{numberOf(t)}</span>
        <Badge tone={priority.tone}>{priority.label}</Badge>
        <Badge tone={STATUS_TONE[t.status]}>{howFar(t)}</Badge>
        {t.emergency && <Badge tone="danger">Emergency</Badge>}
        <Overdue ticket={t} />
      </div>
      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <div className="space-y-4">
          <Conversation ticket={t} />
          <Answer ticket={t} sent={answered} onSent={setAnswered} />
          <Note ticket={t} onSaved={() => setAnswered(false)} />
        </div>
        <div className="space-y-4">
          <InHand ticket={t} onChanged={() => setAnswered(false)} />
          <About ticket={t} />
          <Times ticket={t} />
        </div>
      </div>
    </>
  );
}

interface Said { at: string; who: string; text: string; by: "them" | "us" | "note" | "shop"; children?: ReactNode }
/** Each has its own colour, and says in words who can read it. */
const SAID: Record<Said["by"], { box: string; seen?: string }> = {
  them: { box: "border-border bg-surface" },
  us: { box: "border-transparent bg-surface-muted sm:ml-10" },
  shop: { box: "border-warning bg-surface", seen: "The shop's reply. Only our team sees it." },
  note: { box: "border-dashed border-border bg-accent-soft", seen: "A note. Only our team sees it." },
};

/** Everything that was said, in the order of time: what was asked, the answers, what the shop says about it, and our own notes. */
function Conversation({ ticket: t }: { ticket: SupportTicket }) {
  const api = useApi();
  const photos = t.photos ?? 0;
  const said: Said[] = [{ at: t.created_at, who: whoAsked(t), text: firstWords(t), by: "them", children: photos > 0 && (
    <div className="mt-3 grid grid-cols-1 gap-3 min-[400px]:grid-cols-2">
      {Array.from({ length: photos }, (_, n) => (
        <PrivateFile key={n} id={["ticket", t.id, n]} load={() => api.support.photo(t.id, n)} label={`Photo ${n + 1} of ${photos}`} />
      ))}
    </div>
  ) }];
  for (const { at, from, text, by_name } of t.messages ?? []) {
    said.push(from === "team" ? { at, who: by_name ?? "Our team", text, by: "us" } : { at, who: by_name ?? whoAsked(t), text, by: "them" });
  }
  // An answer from before there were conversations.
  if (!t.messages && t.resolution) said.push({ at: t.updated_at, who: "Our team", text: t.resolution, by: "us" });
  if (t.shop_response) said.push({ at: t.shop_response.at, who: t.shop_response.by_name ?? t.restaurant_name ?? "The shop", text: t.shop_response.text, by: "shop" });
  for (const { at, by, text } of t.notes ?? []) said.push({ at, who: by, text, by: "note" });
  said.sort((a, b) => Date.parse(a.at) - Date.parse(b.at));
  return (
    <ol aria-label="What was said" className="space-y-3">
      {said.map(({ by, at, who, text, children }, i) => (
        <li key={i} className={cn("break-words rounded-md border p-4 text-sm", SAID[by].box)}>
          <p className="flex flex-wrap justify-between gap-x-3"><strong className="min-w-0">{who}</strong><span className="text-xs text-muted">{formatWhen(at)}</span></p>
          {SAID[by].seen && <p className="text-xs font-semibold">{SAID[by].seen}</p>}
          <p className="mt-1 whitespace-pre-line">{text}</p>
          {children}
        </li>
      ))}
    </ol>
  );
}

function Answer({ ticket: t, sent, onSent }: { ticket: SupportTicket; sent: boolean; onSent: (sent: boolean) => void }) {
  const me = useMe();
  const [text, setText] = useState("");
  const send = useChange(t.id, () => { setText(""); onSent(true); });
  const words = text.trim();
  const other = t.assigned_to && t.assigned_to !== me.data?.uid && !isEnded(t);
  const answer = (change: Change) => { onSent(false); send.run({ ...change, resolution: words }); };
  return (
    <Card className="p-5">
      <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); answer({}); }}>
        <Field label="Your answer" htmlFor="answer" hint={`${whoAsked(t)} reads this and gets a notice.${other ? ` ${t.assigned_name ?? "Somebody else"} has this request.` : ""}`}>
          <Textarea id="answer" value={text} maxLength={2000} disabled={send.busy} onChange={(e) => setText(e.target.value)} />
        </Field>
        <div className="flex flex-wrap gap-2">
          <Button type="submit" className="min-h-11" loading={send.busy} disabled={!words}>Answer</Button>
          {!isEnded(t) && <Button variant="secondary" className={LONG_LABEL} disabled={!words || send.busy} onClick={() => answer({ status: "resolved" })}>Answer and solve</Button>}
        </div>
        <p role="status" className="text-sm font-semibold">{sent && "Your answer was sent."}</p>
        <Refused error={send.error} />
      </form>
    </Card>
  );
}

function Note({ ticket: t, onSaved }: { ticket: SupportTicket; onSaved: () => void }) {
  const [text, setText] = useState("");
  const save = useChange(t.id, () => { setText(""); onSaved(); });
  return (
    <Card className="p-5">
      <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); save.run({ note: text.trim() }); }}>
        <Field label="A note for our team" htmlFor="note" hint={`Only our team reads it, never ${t.opened_by_name ?? "the one who asked"} or the shop.`}>
          <Textarea id="note" value={text} maxLength={2000} disabled={save.busy} onChange={(e) => setText(e.target.value)} />
        </Field>
        <Button type="submit" variant="outline" className="min-h-11" loading={save.busy} disabled={!text.trim()}>Save the note</Button>
        <Refused error={save.error} />
      </form>
    </Card>
  );
}

/** Who has it, how urgent it is, and what else can be done with it. One thing at a time: all of it is one step. */
function InHand({ ticket: t, onChanged }: { ticket: SupportTicket; onChanged: () => void }) {
  const me = useMe();
  const can = useCan();
  const [urgency, setUrgency] = useState<string | null>(null); // chosen, and not saved yet
  const [open, setOpen] = useState<"pass" | "senior" | "refund" | null>(null);
  const close = () => setOpen(null);
  const change = useChange(t.id, () => { setUrgency(null); close(); onChanged(); });
  const start = (what: typeof open) => { change.clear(); setOpen(what); };
  const mine = !!t.assigned_to && t.assigned_to === me.data?.uid;
  const ended = isEnded(t);
  const asker = t.opened_by_role ?? "customer";
  // What it is about and has not gone back yet: a refund from the order's page counts too.
  const things = t.still_missing ?? (t.lines ?? []).flatMap(({ line, quantity }) => (line == null ? [] : [{ line, quantity }]));
  const allBack = t.still_missing?.length === 0 && !!t.lines?.length;
  return (
    <Card className="space-y-4 p-5 text-sm">
      <h2 className="font-semibold">{t.assigned_to ? (mine ? "You have this request" : `${t.assigned_name ?? "Somebody of our team"} has it`) : "Nobody has it yet"}</h2>
      <div className="flex flex-wrap gap-2">
        {!mine && !ended && <Button className="min-h-11" loading={change.busy} disabled={!me.data} onClick={() => change.run({ assigned_to: "me" })}>Take it</Button>}
        {!ended && <Button variant="outline" className="min-h-11" disabled={change.busy} onClick={() => start("pass")}>Pass on to…</Button>}
        {!ended && t.status !== "escalated" && <Button variant="outline" className="min-h-11" disabled={change.busy} onClick={() => start("senior")}>Ask a senior</Button>}
        {ended && <Button variant="outline" className="min-h-11" loading={change.busy} onClick={() => change.run({ status: "in_progress" })}>Open it again</Button>}
      </div>
      {t.escalation_reason && t.status === "escalated" && <p className="break-words"><strong>Why a senior should look at it:</strong> {t.escalation_reason}</p>}
      <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); change.run({ priority: urgency }); }}>
        <div className="min-w-0 flex-1">
          <Field label="How urgent is it?" htmlFor="urgency">
            <Select id="urgency" value={urgency ?? t.priority} disabled={change.busy} onChange={(e) => setUrgency(e.target.value)}>
              {Object.entries(PRIORITY).map(([key, { label }]) => <option key={key} value={key}>{label}</option>)}
            </Select>
          </Field>
        </div>
        {urgency && urgency !== t.priority && <Button type="submit" variant="outline" className="min-h-11" loading={change.busy}>Save</Button>}
      </form>
      {t.order_refunds ? t.order_refunds.length > 0 && (
        <div className="space-y-2 border-t border-border pt-4">
          <h3 className="font-semibold">Refunds of this order</h3>
          <RefundList refunds={t.order_refunds} />
        </div>
      ) : t.refund && (
        <p className="break-words">
          Refund of <strong>{formatNaira(t.refund.amount_kobo)}</strong> <Badge tone={REFUND_STATUS[t.refund.status]?.tone}>{REFUND_STATUS[t.refund.status]?.label ?? t.refund.status.replaceAll("_", " ")}</Badge>
          {t.refund.decision_note && <span className="block text-xs text-muted">{t.refund.decision_note}</span>}
        </p>
      )}
      {t.order_id && asker === "customer" && can("refunds:request") && (
        <Button variant="outline" className={LONG_LABEL} disabled={change.busy} onClick={() => start("refund")}>Refund the customer</Button>
      )}
      {!open && <Refused error={change.error} />}
      {open === "pass" && <PassOn ticket={t} send={change} onClose={close} />}
      {open === "senior" && <Senior ticket={t} send={change} onClose={close} />}
      {open === "refund" && (
        <RefundDialog orderId={t.order_id!} title="Refund the customer" action="Answer, and ask for the refund" noShop={!t.restaurant_id} onClose={close}
          startWith={{ reason_code: REASON[t.category], lines: things }} note={allBack ? "What this request is about was refunded already." : undefined}
          words={{ label: "Answer to the customer", hint: `${whoAsked(t)} reads this and gets a notice.`, most: 2000 }}
          send={{ ...change, run: ({ words, liability, ...wish }) => change.run({ ...wish, resolution: words, refund_liability: liability }) }} />
      )}
    </Card>
  );
}

/** To a colleague, or back to nobody. */
function PassOn({ ticket: t, send, onClose }: { ticket: SupportTicket; send: Step; onClose: () => void }) {
  const api = useApi();
  const me = useMe();
  const people = useQuery({ queryKey: ["support-people"], queryFn: () => api.admin.supportPeople(), ...SAYS_SO });
  const [to, setTo] = useState("");
  const [note, setNote] = useState("");
  const others = people.data?.filter((p) => p.uid !== t.assigned_to && p.uid !== me.data?.uid) ?? [];
  return (
    <Dialog title="Pass it on" onClose={onClose} footer={
      <DialogButtons onClose={onClose}>
        <Button className="min-h-11" loading={send.busy} disabled={!to} onClick={() => send.run({ assigned_to: to === "nobody" ? null : to, note: note.trim() || undefined })}>Pass it on</Button>
      </DialogButtons>
    }>
      {!people.data ? (
        people.isFetching ? <Skeleton className="h-40" /> : <ErrorState message={people.error?.message ?? "Unavailable"} onRetry={() => people.refetch()} />
      ) : (
        <fieldset disabled={send.busy} className="min-w-0 space-y-4">
          <Field label="Who should have it?" htmlFor="pass-to" hint={others.length ? undefined : "Nobody else works on requests yet. An administrator adds people on the Team page."}>
            <Select id="pass-to" value={to} onChange={(e) => setTo(e.target.value)}>
              <option value="">Choose somebody…</option>
              {others.map((p) => <option key={p.uid} value={p.uid}>{p.name}</option>)}
              {t.assigned_to && <option value="nobody">Nobody: whoever is free takes it</option>}
            </Select>
          </Field>
          <Field label="What should they know? (optional)" htmlFor="pass-note" hint="Only our team reads it.">
            <Textarea id="pass-note" value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />
          </Field>
          <Refused error={send.error} />
        </fieldset>
      )}
    </Dialog>
  );
}

function Senior({ ticket: t, send, onClose }: { ticket: SupportTicket; send: Step; onClose: () => void }) {
  const [why, setWhy] = useState("");
  return (
    <Dialog title="Ask a senior to look at it" onClose={onClose} footer={
      <DialogButtons onClose={onClose}>
        <Button className="min-h-11" loading={send.busy} disabled={!why.trim()} onClick={() => send.run({ status: "escalated", note: why.trim() })}>Ask a senior</Button>
      </DialogButtons>
    }>
      <fieldset disabled={send.busy} className="min-w-0 space-y-4">
        <p className="text-sm">{whoAsked(t)} is told that a senior member of our team has the request now.</p>
        <Field label="Why?" htmlFor="senior-why" hint="Only our team reads it.">
          <Textarea id="senior-why" value={why} maxLength={2000} onChange={(e) => setWhy(e.target.value)} />
        </Field>
        <Refused error={send.error} />
      </fieldset>
    </Dialog>
  );
}

/** The things, the order and the people that it is about, with the pages that belong to them for those who may open them. */
function About({ ticket: t }: { ticket: SupportTicket }) {
  const can = useCan();
  const asked = t.opened_by_role ?? "customer";
  const links: [href: string, name: string][] = [];
  if (t.order_id && can("orders:read_all")) links.push([`/orders/${t.order_id}`, `Order ${t.order_code ? `#${t.order_code}` : "page"}`]);
  if (asked === "customer" && can("users:read")) links.push([`/customers/${t.opened_by}`, "The customer's page"]);
  if (t.restaurant_id && can("restaurants:manage")) links.push([`/restaurants/${t.restaurant_id}`, `About ${t.restaurant_name ?? "the shop"}`]);
  const rider = t.rider_id ?? (asked === "rider" ? t.opened_by : null);
  if (rider && can("riders:manage")) links.push([`/riders/${rider}`, `About ${t.rider_name ?? "the rider"}`]);
  return (
    <Card className="space-y-2 break-words p-5 text-sm">
      <h2 className="font-semibold">What it is about</h2>
      {!!t.lines?.length && <ul className="space-y-1">{t.lines.map((l, i) => <li key={i}>{l.quantity} × {l.name}</li>)}</ul>}
      <p>{whoAsked(t)}</p>
      {t.restaurant_name && <p>Shop: {t.restaurant_name}</p>}
      {t.rider_name && <p>Rider: {t.rider_name}</p>}
      {t.payment_reference && <p>Payment {t.payment_reference}</p>}
      <p className="flex flex-wrap gap-x-4 font-semibold text-primary-strong">
        {links.map(([href, name]) => <Link key={href} href={href} className="inline-flex min-h-11 items-center">{name}</Link>)}
      </p>
    </Card>
  );
}

/** When it was asked, answered and solved, and until when it should be. */
function Times({ ticket: t }: { ticket: SupportTicket }) {
  const times: [what: string, at: string | null | undefined][] = [
    ["Asked", t.created_at], ["First answer", t.first_answer_at], ["Opened again", t.reopened_at], ["They wait since", t.waiting_since],
    ["Answer until", t.answer_due_at], ["Solve until", t.solve_due_at], ["Passed on to a senior", t.escalated_at], ["Solved", t.resolved_at],
  ];
  return (
    <Card className="p-5 text-sm">
      <h2 className="mb-2 font-semibold">Times</h2>
      <dl className="space-y-1">
        {times.map(([what, at]) => at && (
          <div key={what} className="flex justify-between gap-3"><dt className="text-muted">{what}</dt><dd className="whitespace-nowrap text-right tabular-nums">{formatWhen(at)}</dd></div>
        ))}
      </dl>
      {t.rating != null && <p className="mt-3 break-words">They gave our help {t.rating} of 5 stars{t.rating_comment ? `: ${t.rating_comment}` : ""}</p>}
    </Card>
  );
}
