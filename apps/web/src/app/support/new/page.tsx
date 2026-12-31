"use client";

import { formatWhen, type MyTicket, type Order, type TicketCategory } from "@gudmeal/api-client";
import { Button, ErrorState, Field, Input, Skeleton, Textarea } from "@gudmeal/ui";
import { useQuery, useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { ArrowLeft, Check, CheckCircle2, ChevronRight, X } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState, type Dispatch, type ReactNode, type SetStateAction } from "react";
import { askAroundFirst } from "@/components/order-forms";
import { Problem } from "@/components/order-parts";
import { PhotoButton } from "@/components/photo-button";
import { RequireAuth } from "@/components/require-auth";
import { Stepper } from "@/components/stepper";
import { useApi } from "@/lib/api";
import { useAction } from "@/lib/order-actions";
import { orderTitle } from "@/lib/orders";
import { smallerPhoto } from "@/lib/photo";
import { problemsWith, whichThings } from "@/lib/requests";

/** As many as our team takes with one request. */
const MOST_PHOTOS = 4;
const LIST = "divide-y divide-border overflow-hidden rounded-2xl border border-border";
const ROW = "flex min-h-14 w-full items-center gap-3 p-4 text-left hover:bg-surface-muted";
const LINK = "inline-flex min-h-11 items-center justify-center font-bold text-primary underline";

interface Photo { id: number; data: string; state: "new" | "sending" | "sent" | "failed"; problem?: string }
/** What is going to be sent. */
interface Draft {
  order: Order | null;
  category: TicketCategory | null;
  /** Which lines of the order, and how many of each. */
  things: Record<number, number>;
  photos: Photo[];
  words: string;
  /** The reference of a payment, when no order says which one it is. */
  payment: string;
}
type Step = "order" | "what" | "things" | "photos" | "words";

/** "Report a problem" with an order (`?order=`), about a payment (`?payment=`, its reference), or about anything else. */
export default function NewRequestPage() {
  return <Suspense><RequireAuth><Start /></RequireAuth></Suspense>;
}

function Start() {
  const params = useSearchParams();
  const api = useApi();
  const orderId = params.get("order");
  const order = useQuery({
    queryKey: ["order", orderId], queryFn: () => api.orders.get(orderId!), enabled: Boolean(orderId), networkMode: "always",
  });
  if (!orderId) return <NewRequest payment={params.get("payment") ?? ""} />;
  if (order.data) return <NewRequest key={orderId} from={order.data} />;
  return (
    <div className="container-page max-w-xl py-8">
      {order.error ? <ErrorState message={order.error.message} onRetry={() => order.refetch()} /> : <Skeleton className="h-96" />}
    </div>
  );
}

/** One question at a time. `from`: the order that they came from, so that nobody is asked for it. */
function NewRequest({ from, payment = "" }: { from?: Order; payment?: string }) {
  const api = useApi();
  const orders = useQuery({
    queryKey: ["orders", "latest"], queryFn: () => api.orders.list(10), enabled: !from && !payment, networkMode: "always",
  });
  const [draft, setDraft] = useState<Draft>({
    order: from ?? null, category: payment ? "payment" : null, things: {}, photos: [], words: "", payment,
  });
  const [step, setStep] = useState<Step>(from ? "what" : payment ? "photos" : "order");
  const [moved, setMoved] = useState(false);
  const { send, upload } = useSending(draft, setDraft);

  const { order, category } = draft;
  const which = category && whichThings(category, order);
  const noChoice = Boolean(from || payment || orders.data?.length === 0);
  const steps: Step[] = [...(noChoice ? [] : ["order" as const]), "what", ...(which ? ["things" as const] : []), "photos", "words"];
  const at = Math.max(0, steps.indexOf(step));
  const go = (to: Step) => { setMoved(true); setStep(to); };
  const write = (change: Partial<Draft>) => setDraft((d) => ({ ...d, ...change }));

  if (send.isSuccess) {
    const request = send.data;
    return <Sent request={request} order={order} photos={draft.photos} busy={upload.isPending} onTryAgain={() => { if (request) upload.mutate(request.id); }} />;
  }
  const about = [
    order && `${orderTitle(order)} · #${order.short_code}`,
    steps[at] !== "what" && problemsWith(order).find((p) => p.id === category)?.label,
  ].filter(Boolean);
  const question = {
    step: at + 1, of: category ? steps.length : null, focus: moved, onBack: at > 0 && !send.isPending ? () => go(steps[at - 1]!) : undefined,
  };
  const next = <Button block size="lg" onClick={() => go(steps[at + 1]!)}>Next</Button>;
  return (
    <div className="container-page max-w-xl space-y-5 pb-28 pt-6 md:pb-12">
      <div>
        <h1 className="text-4xl font-black tracking-tight">{from ? "Report a problem" : "Ask our team"}</h1>
        {about.map((line) => <p key={line as string} className="mt-1 break-words text-muted">{line}</p>)}
      </div>
      {steps[at] === "order" && (
        <Question key="order" title="Which order is it about?" {...question}>
          <Orders orders={orders} onChoose={(o) => { write({ order: o, category: null, things: {} }); go("what"); }} />
        </Question>
      )}
      {steps[at] === "what" && (
        <Question key="what" title={order ? "What is wrong?" : "What is it about?"} {...question}>
          <Problems order={order} chosen={category} onChoose={(id) => { write({ category: id }); go(whichThings(id, order) ? "things" : "photos"); }} />
        </Question>
      )}
      {steps[at] === "things" && (
        <Question key="things" title={which!} {...question}>
          <Things order={order!} chosen={draft.things} onChange={(things) => write({ things })} />
          {next}
        </Question>
      )}
      {steps[at] === "photos" && (
        <Question key="photos" title="Do you have a photo?" {...question}>
          <Photos photos={draft.photos} onChange={(change) => setDraft((d) => ({ ...d, photos: change(d.photos) }))} />
          {next}
        </Question>
      )}
      {steps[at] === "words" && (
        <Question key="words" title="What happened?" {...question}>
          <Words draft={draft} optional={Boolean(which) && Object.keys(draft.things).length > 0} busy={send.isPending} error={send.error}
            onChange={write} onSend={() => send.mutate()} />
        </Question>
      )}
    </div>
  );
}

/** Sends the request, and then its photos: they come after it, so that one which fails can't lose it. */
function useSending(draft: Draft, setDraft: Dispatch<SetStateAction<Draft>>) {
  const api = useApi();
  const qc = useQueryClient();
  const { order, category, things, photos, payment } = draft;
  const words = draft.words.trim();

  const upload = useAction<void, string>({
    mutationFn: async (request) => {
      const mark = (photo: Photo, state: Photo["state"], problem?: string) => setDraft((d) => (
        { ...d, photos: d.photos.map((p) => (p.id === photo.id ? { ...p, state, problem } : p)) }
      ));
      for (const photo of photos.filter((p) => p.state !== "sent")) {
        mark(photo, "sending");
        try {
          qc.setQueryData(["request", request], await api.support.addPhoto(request, photo.data));
          mark(photo, "sent");
        } catch (error) {
          mark(photo, "failed", (error as Error).message);
        }
      }
    },
  });
  const send = useAction<MyTicket | null>({
    mutationFn: () => (category === "not_received" ? itNeverCame(order!.id) : api.support.open({
      role: "customer", category: category!, description: words, order_id: order?.id,
      lines: whichThings(category!, order) ? Object.entries(things).map(([line, quantity]) => ({ line: Number(line), quantity })) : undefined,
      payment_reference: (category === "payment" && !order && payment.trim()) || undefined,
    })),
    onSuccess: (request) => {
      void qc.invalidateQueries({ queryKey: ["my-tickets"] });
      if (!request) return;
      qc.setQueryData(["request", request.id], request);
      if (photos.length > 0) upload.mutate(request.id);
    },
  });

  /** This puts the order under review, and the server opens the request for that by itself, maybe a moment later. */
  async function itNeverCame(id: string): Promise<MyTicket | null> {
    qc.setQueryData(["order", id], await api.orders.dispute(id, words));
    for (let tries = 0; tries < 5; tries++) {
      if (tries > 0) await new Promise((later) => setTimeout(later, 1000));
      const mine = await api.support.mine("customer").catch(() => []);
      const request = mine.find((t) => t.order_id === id && t.category === "not_received" && t.status !== "resolved" && t.status !== "closed");
      if (request) return request;
    }
    return null;
  }
  return { send, upload };
}

/** A step: its question, how far it is, and the way back to the one before. */
function Question({ title, step, of, focus, onBack, children }: {
  title: string; step: number; of: number | null; focus: boolean; onBack?: () => void; children: ReactNode;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  // The page stays and only the question changes: the new one is read out, and starts at its top.
  useEffect(() => { if (focus) heading.current?.focus(); }, [focus]);
  return (
    <section className="space-y-4">
      <div>
        <p className="text-sm text-muted">Step {step}{of && ` of ${of}`}</p>
        <h2 ref={heading} tabIndex={-1} className="scroll-mt-24 text-2xl font-extrabold outline-none">{title}</h2>
      </div>
      {children}
      {onBack && <Button variant="ghost" className="min-h-11" onClick={onBack}><ArrowLeft className="size-4" aria-hidden="true" /> Back</Button>}
    </section>
  );
}

function Orders({ orders, onChoose }: { orders: UseQueryResult<Order[]>; onChoose: (order: Order | null) => void }) {
  return (
    <>
      {!orders.data && (orders.error
        ? <ErrorState message={orders.error.message} onRetry={() => orders.refetch()} />
        : <Skeleton className="h-40" />)}
      <ul className={LIST}>
        {orders.data?.map((o) => (
          <li key={o.id}>
            <button type="button" className={ROW} onClick={() => onChoose(o)}>
              <span className="min-w-0 flex-1">
                <span className="block break-words font-semibold">{orderTitle(o)}</span>
                <span className="block text-sm text-muted">#{o.short_code} · {formatWhen(o.created_at)} · {o.progress.label}</span>
              </span>
              <ChevronRight className="size-5 shrink-0 text-muted" aria-hidden="true" />
            </button>
          </li>
        ))}
        <li>
          <button type="button" className={ROW} onClick={() => onChoose(null)}>
            <span className="flex-1 font-semibold">It is not about an order</span>
            <ChevronRight className="size-5 shrink-0 text-muted" aria-hidden="true" />
          </button>
        </li>
      </ul>
      {!!orders.data?.length && (
        <p className="text-sm text-muted">
          An older one? Open it under <Link href="/orders" className={LINK}>Orders</Link> and press “Report a problem”.
        </p>
      )}
    </>
  );
}

function Problems({ order, chosen, onChoose }: { order: Order | null; chosen: TicketCategory | null; onChoose: (id: TicketCategory) => void }) {
  return (
    <ul className={LIST}>
      {problemsWith(order).map((p) => (
        <li key={p.id}>
          <button type="button" aria-pressed={chosen === p.id} className={ROW} onClick={() => onChoose(p.id)}>
            <span className="flex-1 font-semibold">{p.label}</span>
            {chosen === p.id
              ? <Check className="size-5 shrink-0 text-primary" aria-hidden="true" />
              : <ChevronRight className="size-5 shrink-0 text-muted" aria-hidden="true" />}
          </button>
        </li>
      ))}
    </ul>
  );
}

/** The things of the order to tick, and how many of each. */
function Things({ order, chosen, onChange }: { order: Order; chosen: Draft["things"]; onChange: (things: Draft["things"]) => void }) {
  function tick(line: number, quantity: number | null) {
    const { [line]: _before, ...others } = chosen;
    onChange(quantity ? { ...others, [line]: quantity } : others);
  }
  return (
    <ul className={LIST}>
      {order.lines.map((line, i) => (
        <li key={i} className="p-4">
          <label className="flex min-h-11 cursor-pointer items-center gap-3">
            <input type="checkbox" className="size-5 shrink-0 accent-primary" checked={Boolean(chosen[i])} onChange={(e) => tick(i, e.target.checked ? line.quantity : null)} />
            <span className="min-w-0 break-words">
              <span className="block font-semibold">{line.quantity} × {line.name}</span>
              {line.selection_labels.length > 0 && <span className="block text-sm text-muted">{line.selection_labels.join(" · ")}</span>}
            </span>
          </label>
          {!!chosen[i] && line.quantity > 1 && (
            <div className="flex flex-wrap items-center gap-3 pl-8 text-sm">
              <span>How many of them?</span>
              <Stepper name={line.name} value={chosen[i]!} max={line.quantity} onChange={(n) => tick(i, n)} />
            </div>
          )}
        </li>
      ))}
    </ul>
  );
}

function Photos({ photos, onChange }: { photos: Photo[]; onChange: (change: (photos: Photo[]) => Photo[]) => void }) {
  const [opening, setOpening] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  async function add(files: File[]) {
    setOpening(true);
    setProblem(null);
    for (const file of files) {
      try {
        const data = await smallerPhoto(file);
        onChange((all) => (all.length < MOST_PHOTOS ? [...all, { id: Math.max(0, ...all.map((p) => p.id)) + 1, data, state: "new" }] : all));
      } catch (error) {
        setProblem((error as Error).message);
      }
    }
    setOpening(false);
  }
  return (
    <div className="space-y-3">
      <p className="text-sm text-muted">It helps us to see what is wrong. You can send up to {MOST_PHOTOS} photos, or go on without one.</p>
      {photos.length > 0 && (
        <ul className="grid grid-cols-2 gap-3" aria-label="Your photos">
          {photos.map((p, i) => (
            <li key={p.id} className="relative">
              {/* eslint-disable-next-line @next/next/no-img-element -- it is only in this browser */}
              <img src={p.data} alt={`Photo ${i + 1}`} className="aspect-square w-full rounded-lg border border-border object-cover" />
              <button type="button" aria-label={`Remove photo ${i + 1}`} onClick={() => onChange((all) => all.filter((other) => other.id !== p.id))}
                className="absolute right-1 top-1 grid size-11 place-items-center rounded-full border border-border bg-surface hover:bg-surface-muted">
                <X className="size-5" aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
      )}
      {photos.length < MOST_PHOTOS && <PhotoButton label={opening ? "Opening the photo…" : "Add a photo"} multiple disabled={opening} onChoose={(files) => void add(files)} />}
      {problem && <p role="alert" className="text-sm text-danger">{problem}</p>}
    </div>
  );
}

/** `optional`: the things of the order say already what it is about. */
function Words({ draft, optional, busy, error, onChange, onSend }: {
  draft: Draft; optional: boolean; busy: boolean; error: Error | null; onChange: (change: Partial<Draft>) => void; onSend: () => void;
}) {
  const { order, category } = draft;
  const neverCame = category === "not_received";
  const [empty, setEmpty] = useState(false);
  return (
    <form className="space-y-4" onSubmit={(e) => {
      e.preventDefault();
      const missing = !optional && !draft.words.trim();
      setEmpty(missing);
      if (!missing) onSend();
    }}>
      {neverCame && <p>{askAroundFirst(order!)}</p>}
      <Field label="In a few words" htmlFor="words" hint={optional ? "You can leave it empty" : undefined}
        error={empty ? "Tell us in a few words what happened" : undefined}>
        <Textarea id="words" rows={5} value={draft.words} maxLength={neverCame ? 500 : 2000} disabled={busy}
          onChange={(e) => { onChange({ words: e.target.value }); setEmpty(false); }} />
      </Field>
      {category === "payment" && !order && (
        <Field label="Payment reference (optional)" htmlFor="payment" hint="You find it in the e-mail about your payment">
          <Input id="payment" value={draft.payment} maxLength={120} autoComplete="off" disabled={busy} onChange={(e) => onChange({ payment: e.target.value })} />
        </Field>
      )}
      <Problem error={error} />
      <Button type="submit" block size="lg" loading={busy}>Send</Button>
    </form>
  );
}

/** The request is with our team from here on. `request`: null while the server is still opening it. */
function Sent({ request, order, photos, busy, onTryAgain }: {
  request: MyTicket | null; order: Order | null; photos: Photo[]; busy: boolean; onTryAgain: () => void;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  const failed = photos.filter((p) => p.state === "failed");
  return (
    <div className="container-page max-w-xl space-y-5 pb-28 pt-10 text-center md:pb-12">
      <CheckCircle2 className="mx-auto size-12 text-secondary" aria-hidden="true" />
      <h1 ref={heading} tabIndex={-1} className="break-words font-display text-3xl outline-none">
        {request?.reference ? `Sent. Your number is ${request.reference}` : "Sent to our team"}
      </h1>
      {request?.answer_text && <p>{request.answer_text}</p>}
      {!request && <p>You find it under Support in a moment.{photos.length > 0 && " Please add your photos there."}</p>}
      {request && photos.length > 0 && (
        busy ? <p role="status" className="text-sm text-muted">Sending your photos… Please keep this page open.</p>
          : failed.length === 0 ? <p role="status" className="text-sm text-muted">{photos.length === 1 ? "Your photo is" : `Your ${photos.length} photos are`} with it.</p>
            : (
              <div role="alert" className="space-y-3 rounded-2xl border border-border p-4 text-sm">
                <p className="font-semibold">{failed.length === 1 ? "1 photo was" : `${failed.length} photos were`} not sent. Your request itself is with us.</p>
                <p className="text-danger">{failed[0]!.problem}</p>
                <Button variant="outline" className="min-h-11" onClick={onTryAgain}>Try again</Button>
              </div>
            )
      )}
      <div className="grid gap-2">
        <Link href={request ? `/support/${request.id}` : "/support"}
          className="inline-flex min-h-12 items-center justify-center rounded-full bg-primary px-6 py-2 font-semibold text-on-primary hover:bg-primary-strong">
          {request ? "Open your request" : "Go to Support"}
        </Link>
        {order && <Link href={`/orders/${order.id}`} className={LINK}>Back to your order</Link>}
      </div>
    </div>
  );
}
