"use client";

import { formatNaira, formatWhen, type ChangeAnswer, type Order, type OrderChange } from "@gudmeal/api-client";
import { Button, cn } from "@gudmeal/ui";
import { CircleCheck, CircleHelp, Clock, TriangleAlert } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { CHOICES } from "@/components/if-unavailable";
import { LONG_LABEL, Problem } from "@/components/order-parts";
import { Sheet } from "@/components/sheet";
import { useApi } from "@/lib/api";
import { useOrderAction } from "@/lib/order-actions";
import { isPackage, openQuestions } from "@/lib/orders";

type Answer = { id: string; answer: ChangeAnswer };
type Sending = { mutate: (answer: Answer) => void; isPending: boolean; error: Error | null; variables: Answer | undefined };

/**
 * Something of the order is sold out, and the customer says what happens (ADR-0046): one button for each answer that the
 * server takes. What became of it is said in the same place, also when it was decided somewhere else in the meantime.
 */
export function SoldOutQuestions({ order: o }: { order: Order }) {
  const api = useApi();
  const send = useOrderAction<Answer>(o.id, ({ id, answer }) => api.orders.answerChange(o.id, id, answer));
  const open = openQuestions(o);
  const [asked, setAsked] = useState<string[]>([]); // everything that was open since the page was opened
  const fresh = open.filter((c) => !asked.includes(c.id)).map((c) => c.id);
  if (fresh.length > 0) setAsked([...asked, ...fresh]);
  if (asked.length === 0) return null;
  // An order that was called off says so itself.
  const decided = o.cancellation ? [] : (o.changes ?? []).filter((c) => c.state !== "waiting" && asked.includes(c.id));
  return (
    <div className="space-y-4">
      <div role="status" className="space-y-2 rounded-lg border border-secondary/40 bg-secondary-soft p-4 text-sm font-semibold empty:sr-only">
        {decided.map((c) => (
          <p key={c.id} className="flex items-start gap-2">
            <CircleCheck className="size-5 shrink-0 text-secondary" aria-hidden="true" /> <span>{c.text}</span>
          </p>
        ))}
      </div>
      {open.map((c) => <Question key={c.id} order={o} change={c} send={send} />)}
    </div>
  );
}

function Question({ order: o, change: c, send }: { order: Order; change: OrderChange; send: Sending }) {
  const [asking, setAsking] = useState(false);
  const heading = useId();
  const sent = send.variables?.id === c.id ? send.variables.answer : null; // the last answer, when it was about this one
  const labels: Partial<Record<string, string>> = {
    accept: c.replacement ? `Take the ${c.replacement.name}` : undefined, remove: "Leave it out", cancel_order: "Cancel the order",
  };
  const choices = c.choices ?? [];
  const everything = choices.find((x) => x.answer === "cancel_order")?.refund_kobo ?? 0;
  return (
    <section aria-labelledby={heading} className="space-y-4 rounded-lg border-2 border-accent bg-accent-soft p-5">
      <div role="alert" className="space-y-2 text-sm">
        <h2 id={heading} className="flex items-center gap-2 font-display text-2xl">
          <CircleHelp className="size-6 shrink-0 text-warning" aria-hidden="true" /> Please choose
        </h2>
        <p className="text-base font-semibold">{c.text}</p>
        {!!c.replacement?.selection_labels?.length && <p>{c.replacement.name}: {c.replacement.selection_labels.join(" · ")}</p>}
        {c.note && <p>The shop says: {c.note}</p>}
        {c.allergies?.length > 0 && (
          <p className="flex items-start gap-2 font-bold text-danger">
            <TriangleAlert className="size-5 shrink-0" aria-hidden="true" /> <span>Contains or may contain: {c.allergies.join(", ")}</span>
          </p>
        )}
        {choices.length > 0 && !choices.some((x) => x.answer === "remove") && <p>It is the only thing left in your order.</p>}
      </div>
      {c.answer_by && (
        <p className="flex items-start gap-2 text-sm">
          <Clock className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <span>Please choose until <strong className="whitespace-nowrap">{formatWhen(c.answer_by)}</strong><MinutesLeft from={c.asked_at} until={c.answer_by} /></span>
        </p>
      )}
      <div className="grid gap-2">
        {choices.map(({ answer, refund_kobo }) => labels[answer] && (
          <Button key={answer} block size="lg" variant={answer === "accept" ? "primary" : "outline"} className={cn("min-h-12 flex-wrap", LONG_LABEL)}
            disabled={send.isPending} loading={send.isPending && sent === answer}
            onClick={() => (answer === "cancel_order" ? setAsking(true) : send.mutate({ id: c.id, answer }))}>
            <span>{labels[answer]}</span>
            {refund_kobo > 0 && <span className="text-sm font-normal">{formatNaira(refund_kobo)} back</span>}
          </Button>
        ))}
      </div>
      {sent && <Problem error={send.error} />}
      {asking && (
        <Sheet open onClose={() => setAsking(false)} title="Cancel the whole order?" footer={
          <>
            <Button variant="danger" block size="lg" className={cn("min-h-12", LONG_LABEL)}
              onClick={() => { setAsking(false); send.mutate({ id: c.id, answer: "cancel_order" }); }}>
              Yes, cancel the order
            </Button>
            <Button variant="ghost" block size="lg" onClick={() => setAsking(false)}>Go back</Button>
          </>
        }>
          <p className="text-sm">
            Everything in order #{o.short_code} will be cancelled{everything > 0 && <>, and <strong>{formatNaira(everything)}</strong> is paid back</>}.
            {" "}This cannot be undone.
          </p>
        </Sheet>
      )}
    </section>
  );
}

/** By the clock of this device, which may be wrong: minutes that can't be true are left out. When the time is really over,
 * only the server knows. */
function MinutesLeft({ from, until }: { from: string; until: string }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 10_000);
    return () => clearInterval(timer);
  }, []);
  const minutes = (since: number) => Math.ceil((Date.parse(until) - since) / 60_000);
  const left = minutes(now);
  if (!(left >= 1 && left <= minutes(Date.parse(from)))) return null;
  return <> · {left === 1 ? "1 minute" : `${left} minutes`} left</>;
}

/** What the customer chose for things that are sold out, in the words in which it was chosen, as long as the order is under way. */
export function SoldOutChoice({ order: o }: { order: Order }) {
  if (!o.if_unavailable || isPackage(o) || o.progress.step < 0 || o.progress.step > 4) return null;
  const chosen = CHOICES.find((c) => c.value === o.if_unavailable);
  return chosen ? <p className="text-sm text-muted">If something is sold out: {chosen.label}</p> : null;
}

/** What became of the things that were sold out: it stays under the things of the order. */
export function SoldOutLines({ order: o }: { order: Order }) {
  const decided = o.changes?.filter((c) => c.state !== "waiting") ?? [];
  if (decided.length === 0) return null;
  return (
    <ul aria-label="Changes to your order" className="space-y-1 text-sm text-muted">
      {decided.map((c) => <li key={c.id}>{c.text}</li>)}
    </ul>
  );
}
