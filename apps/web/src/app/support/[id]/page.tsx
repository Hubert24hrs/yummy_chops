"use client";

import { formatWhen, type MyTicket, type TicketMessage } from "@gudmeal/api-client";
import { Badge, Button, Card, ErrorState, Field, Price, Skeleton, Textarea, cn } from "@gudmeal/ui";
import { notifyManager, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { use, useState } from "react";
import { CopyButton } from "@/components/copy-button";
import { LONG_LABEL, Problem, StaleNote } from "@/components/order-parts";
import { PhotoButton } from "@/components/photo-button";
import { PrivatePhoto } from "@/components/private-photo";
import { RequireAuth } from "@/components/require-auth";
import { Sheet } from "@/components/sheet";
import { Stars } from "@/components/stars";
import { useApi } from "@/lib/api";
import { useSeen } from "@/lib/notices";
import { useAction } from "@/lib/order-actions";
import { smallerPhoto } from "@/lib/photo";
import { written } from "@/lib/requests";

const LINK = "inline-flex min-h-11 items-center gap-2 font-bold text-primary underline";

/** One request to our team, as a conversation. A notice about our answer opens this page. */
export default function RequestPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return <RequireAuth><Request key={id} id={id} /></RequireAuth>;
}

function Request({ id }: { id: string }) {
  const api = useApi();
  const request = useQuery({
    queryKey: ["request", id], queryFn: () => api.support.get(id), networkMode: "always", refetchOnMount: "always",
    refetchOnReconnect: true, refetchOnWindowFocus: true, refetchInterval: 30_000,
  });
  return (
    <div className="container-page max-w-2xl space-y-5 pb-28 pt-4 md:pb-12">
      <Link href="/support" className="inline-flex min-h-11 items-center gap-2 text-sm font-semibold text-primary">
        <ArrowLeft className="size-4" aria-hidden="true" /> All your requests
      </Link>
      {request.data ? (
        <>
          {request.error && <StaleNote error={request.error} since={request.dataUpdatedAt} onRetry={() => request.refetch()} />}
          <Conversation request={request.data} />
        </>
      ) : request.error ? (
        <ErrorState message={request.error.message} onRetry={() => request.refetch()} />
      ) : <Skeleton className="h-96" />}
    </div>
  );
}

function Conversation({ request: t }: { request: MyTicket }) {
  const api = useApi();
  const [asking, setAsking] = useState<keyof typeof WORDS | null>(null);
  useSeen((n) => n.data.ticket_id === t.id, t.updated_at);
  const order = t.order_code && [`Order #${t.order_code}`, t.restaurant_name].filter(Boolean).join(" · ");
  return (
    <>
      <div className="space-y-2">
        <h1 className="break-words font-display text-3xl">{t.category_label ?? "Your request"}</h1>
        {t.reference && (
          <div className="flex flex-wrap items-center gap-3">
            <p className="font-bold tracking-wider">{t.reference}</p>
            <CopyButton text={t.reference} label="Copy number" />
          </div>
        )}
        {t.order_id ? <Link href={`/orders/${t.order_id}`} className={LINK}>{order || "See the order"}</Link> : order && <p>{order}</p>}
        {t.payment_reference && <p className="break-words text-sm text-muted">Payment {t.payment_reference}</p>}
        <div role="status" className="space-y-1 text-sm">
          {t.status_label && <Badge tone={t.can?.reply === false ? "neutral" : "info"}>{t.status_label}</Badge>}
          {t.answer_text && <p className="text-muted">{t.answer_text}</p>}
        </div>
      </div>

      <ol className="space-y-3" aria-label="What was written" aria-live="polite">
        <Message at={t.created_at} from="customer" text={t.description}>
          {!!t.lines?.length && (
            <ul className="mb-1 font-semibold">{t.lines.map((ln, i) => <li key={i} className="break-words">{ln.quantity} × {ln.name}</li>)}</ul>
          )}
        </Message>
        {written(t).map((m, i) => <Message key={i} {...m} />)}
      </ol>

      {!!t.photos && (
        <section className="space-y-2" aria-label="Your photos">
          <div className="grid grid-cols-2 gap-3">
            {Array.from({ length: t.photos }, (_, n) => (
              <PrivatePhoto key={n} id={["request", t.id, n]} load={() => api.support.photo(t.id, n)} alt={`Your photo ${n + 1}`} />
            ))}
          </div>
        </section>
      )}

      {t.refund && (
        <Card className="space-y-1 p-4 text-sm">
          <h2 className="text-base font-semibold">Refund of <Price kobo={t.refund.amount_kobo} /></h2>
          <p>{t.refund.text}</p>
          {t.refund.status === "needs_details" && t.order_id && <Link href={`/orders/${t.order_id}`} className={LINK}>Add bank details</Link>}
        </Card>
      )}

      {t.can?.reply && <Reply id={t.id} />}
      {t.can?.photo && <AddPhoto id={t.id} />}
      {t.can?.rate && <Rate id={t.id} />}
      {!!t.rating && (
        <p className="break-words text-sm text-muted">You gave our help {t.rating} of 5 stars.{t.rating_comment && ` “${t.rating_comment}”`}</p>
      )}
      <div className="flex flex-wrap gap-2">
        {t.can?.escalate && (
          <Button variant="outline" className={cn("min-h-11", LONG_LABEL)} onClick={() => setAsking("escalate")}>This is not solved: ask a manager</Button>
        )}
        {t.can?.reopen && <Button variant="outline" className="min-h-11" onClick={() => setAsking("reopen")}>It is not solved</Button>}
      </div>
      {asking && <Words id={t.id} step={asking} onClose={() => setAsking(null)} />}
    </>
  );
}

const WHO: Record<TicketMessage["from"], string> = { customer: "You", team: "Our team", shop: "The shop", rider: "The rider" };

function Message({ at, from, text, children }: TicketMessage & { children?: React.ReactNode }) {
  return (
    <li className={cn("max-w-[90%] rounded-2xl border border-border p-3 text-sm", from === "customer" ? "ml-auto w-fit bg-surface" : "w-fit bg-primary-soft")}>
      <p className="mb-1 text-xs text-muted"><strong>{WHO[from] ?? WHO.team}</strong> · <time dateTime={at}>{formatWhen(at)}</time></p>
      {children}
      <p className="whitespace-pre-line break-words">{text}</p>
    </li>
  );
}

/** Everything that somebody does with their request answers with the request as it is then. `done` comes after the page
 * shows it, so that a sheet which closes then does not give the focus to a button that goes away. */
function useStep<What>(id: string, step: (what: What) => Promise<MyTicket>, done?: () => void) {
  const qc = useQueryClient();
  return useAction<MyTicket, What>({
    mutationFn: step,
    onSuccess: (saved) => {
      qc.setQueryData(["request", id], saved);
      void qc.invalidateQueries({ queryKey: ["my-tickets"] });
      if (done) notifyManager.schedule(done);
    },
  });
}

function Reply({ id }: { id: string }) {
  const api = useApi();
  const [text, setText] = useState("");
  const send = useStep(id, (words: string) => api.support.reply(id, words), () => setText(""));
  return (
    <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); if (text.trim()) send.mutate(text.trim()); }}>
      <Field label="Write to our team" htmlFor="reply">
        <Textarea id="reply" value={text} maxLength={2000} disabled={send.isPending} onChange={(e) => setText(e.target.value)} />
      </Field>
      <Problem error={send.error} />
      <Button type="submit" className="min-h-11" loading={send.isPending} disabled={!text.trim()}>Send</Button>
    </form>
  );
}

function AddPhoto({ id }: { id: string }) {
  const api = useApi();
  const add = useStep(id, async (photo: File) => api.support.addPhoto(id, await smallerPhoto(photo)));
  return (
    <div className="space-y-2">
      <PhotoButton label={add.isPending ? "Sending the photo…" : "Add a photo"} disabled={add.isPending} onChoose={([photo]) => { if (photo) add.mutate(photo); }} />
      <Problem error={add.error} />
    </div>
  );
}

function Rate({ id }: { id: string }) {
  const api = useApi();
  const [stars, setStars] = useState(0);
  const [comment, setComment] = useState("");
  const rate = useStep(id, () => api.support.rate(id, stars, comment.trim() || undefined));
  return (
    <Card className="space-y-3 p-5">
      <h2 className="font-semibold">How was our help?</h2>
      <Stars label="How was our help?" value={stars} onChange={setStars} />
      <Textarea aria-label="Anything to add?" placeholder="Anything to add? (optional)" value={comment} maxLength={1000} onChange={(e) => setComment(e.target.value)} />
      <Problem error={rate.error} />
      <Button className="min-h-11" loading={rate.isPending} disabled={!stars} onClick={() => rate.mutate(undefined)}>Send</Button>
    </Card>
  );
}

const WORDS = {
  escalate: { title: "Ask a manager", label: "What is still open? (optional)", most: 1000 },
  reopen: { title: "It is not solved", label: "What is still wrong?", most: 2000 },
} as const;

/** Some words for our team, before the request goes to somebody else there or starts again. */
function Words({ id, step, onClose }: { id: string; step: keyof typeof WORDS; onClose: () => void }) {
  const api = useApi();
  const { title, label, most } = WORDS[step];
  const [text, setText] = useState("");
  const [empty, setEmpty] = useState(false);
  const send = useStep(id, (words: string) => api.support[step](id, words), onClose);
  function submit() {
    const missing = step === "reopen" && !text.trim();
    setEmpty(missing);
    if (!missing) send.mutate(text.trim());
  }
  return (
    <Sheet open onClose={onClose} title={title} footer={<Button block size="lg" loading={send.isPending} onClick={submit}>Send</Button>}>
      <div className="space-y-4">
        <Field label={label} htmlFor="words" error={empty ? "Tell us in a few words what is still wrong" : undefined}>
          <Textarea id="words" value={text} maxLength={most} disabled={send.isPending} onChange={(e) => { setText(e.target.value); setEmpty(false); }} />
        </Field>
        <Problem error={send.error} />
      </div>
    </Sheet>
  );
}
