"use client";

import { formatWhen, type MyTicket, type TicketMessage } from "@gudmeal/api-client";
import { Badge, Button, Card, ErrorState, Field, Skeleton, Textarea, cn } from "@gudmeal/ui";
import { notifyManager, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Camera, Star } from "lucide-react";
import Link from "next/link";
import { use, useState } from "react";
import { CopyButton } from "@/components/copy-button";
import { Dialog } from "@/components/dialog";
import { PrivatePhoto } from "@/components/private-photo";
import { useAction } from "@/lib/action";
import { useApi } from "@/lib/api";
import { PHOTO_TYPES, shrinkPhoto } from "@/lib/photo";

/** One request to our team, as a conversation. */
export default function RequestPage({ params }: { params: Promise<{ rid: string; tid: string }> }) {
  const { rid, tid } = use(params);
  const api = useApi();
  const request = useQuery({ queryKey: ["request", tid], queryFn: () => api.support.get(tid), refetchInterval: 30_000 });
  return (
    <div className="max-w-2xl space-y-4">
      <Link href={`/r/${rid}/help`} className="inline-flex min-h-11 items-center gap-2 text-sm font-semibold text-primary">
        <ArrowLeft className="size-4" aria-hidden="true" /> All your requests
      </Link>
      {request.isLoading ? <Skeleton className="h-96" /> : !request.data ? (
        <ErrorState message={request.error?.message ?? "Unavailable"} onRetry={() => request.refetch()} />
      ) : <Conversation key={tid} rid={rid} ticket={request.data} />}
    </div>
  );
}

function Conversation({ rid, ticket: t }: { rid: string; ticket: MyTicket }) {
  const api = useApi();
  const [words, setWords] = useState<"escalate" | "reopen" | null>(null);
  // An answer from before conversations were kept has only the last thing that we said.
  const answers = t.messages ?? (t.resolution ? [{ at: t.updated_at, from: "team" as const, text: t.resolution }] : []);
  return (
    <div tabIndex={-1} className="space-y-4 outline-none">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="font-display text-2xl">{t.category_label ?? t.category}</h2>
          <p className="text-sm text-muted">{[t.reference, t.restaurant_name].filter(Boolean).join(" · ")}</p>
        </div>
        {t.reference && <CopyButton text={t.reference} label="Copy number" />}
      </div>
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span role="status"><Badge tone="info">{t.status_label ?? t.status}</Badge></span>
        {t.answer_text && <span className="text-muted">{t.answer_text}</span>}
      </div>
      {t.order_id && (
        <Link href={`/r/${rid}/orders?order=${t.order_id}`} className="inline-flex min-h-11 items-center text-sm font-semibold text-primary underline">See order {t.order_code}</Link>
      )}
      <ol className="space-y-3" aria-label="What was written" aria-live="polite">
        <Message at={t.created_at} from="shop" text={t.description} />
        {answers.map((m, i) => <Message key={i} {...m} />)}
      </ol>
      {!!t.photos && (
        <div className="grid grid-cols-2 gap-3">
          {Array.from({ length: t.photos }, (_, n) => <PrivatePhoto key={n} id={[t.id, n]} load={() => api.support.photo(t.id, n)} alt={`Your photo ${n + 1}`} />)}
        </div>
      )}
      {t.refund && <p className="text-sm font-semibold">{t.refund.text}</p>}
      {t.can?.photo && <AddPhoto id={t.id} />}
      {t.can?.reply && <Reply id={t.id} />}
      {t.can?.rate && <Rate id={t.id} />}
      {t.rating && <p className="text-sm text-muted">You gave our help {t.rating} of 5 stars.{t.rating_comment && ` “${t.rating_comment}”`}</p>}
      <div className="flex flex-wrap gap-2">
        {t.can?.escalate && <Button variant="outline" className="min-h-11" onClick={() => setWords("escalate")}><span className="whitespace-normal">This is not solved: ask a manager</span></Button>}
        {t.can?.reopen && <Button variant="outline" className="min-h-11" onClick={() => setWords("reopen")}>It is not solved</Button>}
      </div>
      {words && <Words id={t.id} step={words} onClose={() => setWords(null)} />}
    </div>
  );
}

function Message({ at, from, text }: TicketMessage) {
  const ours = from === "team";
  return (
    <li className={cn("max-w-[90%] rounded-lg border border-border p-3 text-sm", ours ? "bg-primary-soft" : "ml-auto bg-surface")}>
      <p className="mb-1 text-xs text-muted"><strong>{ours ? "Yummy Chops" : "You"}</strong> · {formatWhen(at)}</p>
      <p className="whitespace-pre-line break-words">{text}</p>
    </li>
  );
}

/** Everything that somebody does with a request answers with the request as it is then. `done`: when the page shows it, so
 * that a dialog which closes then does not give the focus back to a button that is gone. */
function useStep<What = void>(id: string, step: (what: What) => Promise<MyTicket>, done?: () => void) {
  const qc = useQueryClient();
  return useAction({
    mutationFn: step,
    onSuccess: (saved) => {
      qc.setQueryData(["request", id], saved);
      void qc.invalidateQueries({ queryKey: ["requests"] });
      if (done) notifyManager.schedule(done);
    },
  });
}

function Reply({ id }: { id: string }) {
  const api = useApi();
  const [text, setText] = useState("");
  const send = useStep(id, (words: string) => api.support.reply(id, words), () => setText(""));
  return (
    <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); send.run(text.trim()); }}>
      <Field label="Write to our team" htmlFor="reply">
        <Textarea id="reply" value={text} maxLength={2000} disabled={send.isPending} onChange={(e) => setText(e.target.value)} />
      </Field>
      <Button type="submit" className="min-h-11" loading={send.isPending} disabled={!text.trim()}>Send</Button>
      {send.error && <p role="alert" className="text-sm text-danger">{send.error.message}</p>}
    </form>
  );
}

function AddPhoto({ id }: { id: string }) {
  const api = useApi();
  const add = useStep(id, async (file: File) => api.support.addPhoto(id, await shrinkPhoto(file, 1600)));
  return (
    <div className="space-y-1">
      <label className="inline-flex min-h-11 cursor-pointer items-center gap-2 rounded-lg border border-border bg-surface px-3 text-sm font-semibold hover:bg-surface-muted has-focus-visible:ring-2 has-focus-visible:ring-primary">
        <Camera className="size-4" aria-hidden="true" /> {add.isPending ? "Uploading…" : "Add a photo"}
        <input type="file" accept={PHOTO_TYPES.join(",")} className="sr-only" aria-label="Add a photo" disabled={add.isPending}
          onChange={(e) => { const file = e.target.files?.[0]; if (file) add.run(file); e.target.value = ""; }} />
      </label>
      {add.error && <p role="alert" className="text-sm text-danger">{add.error.message}</p>}
    </div>
  );
}

function Rate({ id }: { id: string }) {
  const api = useApi();
  const [stars, setStars] = useState(0);
  const [comment, setComment] = useState("");
  const rate = useStep(id, () => api.support.rate(id, stars, comment.trim() || undefined));
  return (
    <Card className="p-4">
      <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); rate.run(); }}>
        <fieldset>
          <legend className="text-sm font-semibold">How was our help?</legend>
          <div className="flex flex-wrap items-center">
            {[1, 2, 3, 4, 5].map((n) => (
              <label key={n} className="grid size-11 cursor-pointer place-items-center rounded-full has-focus-visible:ring-2 has-focus-visible:ring-primary">
                <input type="radio" name="stars" className="sr-only" aria-label={`${n} of 5 stars`} checked={stars === n} onChange={() => setStars(n)} />
                <Star className={cn("size-6 text-warning", n <= stars && "fill-current")} aria-hidden="true" />
              </label>
            ))}
            {stars > 0 && <span className="ml-2 text-sm">{stars} of 5</span>}
          </div>
        </fieldset>
        <Field label="Anything to add?" htmlFor="comment" hint="You can leave it empty">
          <Textarea id="comment" value={comment} maxLength={1000} onChange={(e) => setComment(e.target.value)} />
        </Field>
        <Button type="submit" className="min-h-11" loading={rate.isPending} disabled={!stars}>Send</Button>
        {rate.error && <p role="alert" className="text-sm text-danger">{rate.error.message}</p>}
      </form>
    </Card>
  );
}

const WORDS = {
  escalate: { title: "Ask a manager", label: "What is still open?", hint: "You can leave it empty", most: 1000 },
  reopen: { title: "It is not solved", label: "What is still wrong?", hint: undefined, most: 2000 },
} as const;

/** Some words for our team before it goes to somebody else there, or starts again. */
function Words({ id, step, onClose }: { id: string; step: keyof typeof WORDS; onClose: () => void }) {
  const api = useApi();
  const { title, label, hint, most } = WORDS[step];
  const [text, setText] = useState("");
  const send = useStep(id, (words: string) => api.support[step](id, words), onClose);
  return (
    <Dialog onClose={onClose} title={title}>
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); send.run(text.trim()); }}>
        <Field label={label} htmlFor="words" hint={hint}>
          <Textarea id="words" value={text} maxLength={most} disabled={send.isPending} onChange={(e) => setText(e.target.value)} />
        </Field>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" className="min-h-11" onClick={onClose}>Cancel</Button>
          <Button type="submit" className="min-h-11" loading={send.isPending} disabled={step === "reopen" && !text.trim()}>Send</Button>
        </div>
        {send.error && <p role="alert" className="text-sm text-danger">{send.error.message}</p>}
      </form>
    </Dialog>
  );
}
