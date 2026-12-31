"use client";

import { formatNaira, nairaToKobo, type RefundLine, type RefundPlan, type RefundProposal } from "@gudmeal/api-client";
import { Button, ErrorState, Field, Input, Select, Skeleton, Textarea } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { Dialog, DialogButtons, LONG_LABEL, Refused } from "@/components/dialog";
import { useApi } from "@/lib/api";
import { SAYS_SO } from "@/lib/asking";
import { useCan } from "@/lib/can";
import { BEARER, inParts, paidAllTheSame } from "@/lib/refunds";

/** What somebody asks for: their words, and what the server needs to know besides, by its own names. */
export interface RefundWish {
  words: string;
  reason_code: string;
  /** Left out when the order stops: then everything goes back. */
  lines?: RefundLine[];
  refund_amount_kobo?: number;
  /** Left out for a package: it has no shop. */
  liability?: RefundPlan["liability"];
}

/** Always what the server says now: another refund, or a step of the order, may have changed it a moment ago. */
const NOW = { staleTime: 0, gcTime: 0, ...SAYS_SO } as const;

/**
 * Money back for an order: why, for which things, how much and who bears it. The server works it out by the refund rules
 * after every change (`GET /v1/admin/orders/{id}/refund-proposal`); the amount and the bearer can be changed. When nothing can
 * be asked for now, it says why (`why_not`) and there is no form: nobody writes an answer that can't be sent.
 *
 * - `send`: the page's own `useStep<RefundWish>`, so that the page can still say what went wrong when this was closed
 *   meanwhile. It sends `reason_code`, `lines`, `refund_amount_kobo` and `liability` on as they are.
 * - `noShop`: a package. Nobody but us can bear its refund.
 * - `startWith`: the reason and the things of a customer's request. What does not fit the order any more is left out.
 * - `note`: what somebody should know before they fill it in.
 * - `words`: the text that goes with it, `least` (3) to `most` (500) characters.
 * - `children`: more fields of the page, after that text.
 */
export function RefundDialog({ orderId, title, action, send, noShop = false, startWith, note, words: ask, children, onClose }: {
  orderId: string; title: string; action: string; noShop?: boolean; note?: string; children?: ReactNode; onClose: () => void;
  send: { run: (wish: RefundWish) => void; busy: boolean; error: Error | null };
  startWith?: { reason_code?: string; lines?: RefundLine[] };
  words: { label: string; hint?: string; least?: number; most?: number };
}) {
  const api = useApi();
  const can = useCan();
  const [code, setCode] = useState(startWith?.reason_code ?? "");
  const [things, setThings] = useState(startWith?.lines ?? []);
  const [amount, setAmount] = useState<string | null>(null); // null: what the rules say
  const [bearer, setBearer] = useState<RefundPlan["liability"] | null>(null); // null: whom the rules say
  const [text, setText] = useState("");
  const words = text.trim();

  const order = useQuery({ queryKey: ["refund-proposal", orderId], queryFn: () => api.admin.refundProposal(orderId), ...NOW });
  const possible = order.data;
  const named = (wanted?: string) => possible?.reasons.find((r) => r.code === wanted);
  // An order that stops has a reason that fits best. For one that the customer has, nobody can guess it.
  const reason = named(code) ?? (possible?.in_full ? named(possible.reason_code) : undefined);
  const left = (line: number) => possible?.lines.find((l) => l.line === line)?.left ?? 0;
  const chosen = things.flatMap(({ line, quantity }) => (left(line) ? [{ line, quantity: Math.min(quantity, left(line)) }] : []));
  const aboutThings = !!reason?.about_items && !possible?.in_full && !!possible?.lines.some((l) => l.left > 0);
  // Without any of them the server takes all of the food.
  const ready = !!reason && (!aboutThings || chosen.length > 0);
  const lines = aboutThings ? chosen : [];
  const proposal = useQuery({
    queryKey: ["refund-proposal", orderId, reason?.code, lines], queryFn: () => api.admin.refundProposal(orderId, reason!.code, lines), enabled: ready, ...NOW,
  });
  const plan = ready ? proposal.data?.plan : undefined;

  const most = proposal.data?.left_kobo ?? possible?.left_kobo ?? 0;
  const kobo = amount === null ? plan?.amount_kobo ?? 0 : nairaToKobo(Number(amount));
  const wrong = kobo > most ? `At most ${formatNaira(most)} can still go back` : amount !== null && !(kobo > 0) ? "Enter an amount" : undefined;
  const who = plan && (bearer ?? plan.liability);
  const whyNot = !possible ? undefined
    : possible.why_not ? possible.why_not
      : possible.in_full && !can("orders:intervene") ? "This order is not over yet. A refund would stop it, and only Operations can do that: pass it on to them."
        : !possible.in_full && most === 0 ? "Nothing is left to give back: all of it was refunded already, or a refund for it is waiting." : undefined;
  const complete = !!plan && words.length >= (ask.least ?? 3) && (possible!.in_full || (kobo > 0 && !wrong));

  const choose = (lineNo: number, quantity: number) => {
    setAmount(null);
    setThings([...chosen.filter((t) => t.line !== lineNo), ...(quantity ? [{ line: lineNo, quantity }] : [])].sort((a, b) => a.line - b.line));
  };
  const submit = () => send.run({
    words, reason_code: reason!.code, ...(noShop ? {} : { liability: who }),
    ...(possible!.in_full ? {} : { lines, refund_amount_kobo: kobo }),
  });

  return (
    <Dialog title={title} onClose={onClose} footer={
      <DialogButtons onClose={onClose} close={whyNot ? "Close" : possible?.in_full ? "Keep the order" : undefined}>
        {possible && !whyNot && (
          <Button variant={possible.in_full ? "danger" : "primary"} className={LONG_LABEL} loading={send.busy} disabled={!complete} onClick={submit}>{action}</Button>
        )}
      </DialogButtons>
    }>
      {!possible ? (
        order.isFetching ? <Skeleton className="h-72" /> : <ErrorState message={order.error?.message ?? "Unavailable"} onRetry={() => order.refetch()} />
      ) : whyNot ? <p className="break-words text-sm">{whyNot}</p> : (
        <fieldset disabled={send.busy} className="min-w-0 space-y-4">
          {note && <p className="rounded-md bg-accent-soft p-3 text-sm">{note}</p>}
          <Field label="What happened?" htmlFor="refund-code">
            <Select id="refund-code" value={reason?.code ?? ""} onChange={(e) => { setCode(e.target.value); setAmount(null); setBearer(null); }}>
              {!reason && <option value="">Choose what happened…</option>}
              {possible.reasons.map((r) => <option key={r.code} value={r.code}>{r.label}</option>)}
            </Select>
          </Field>
          {aboutThings && <Things lines={possible.lines} chosen={chosen} onChoose={choose} />}
          {ready && !plan && (proposal.error
            // Something else may have happened to the order meanwhile: what is possible now is asked again with it.
            ? <ErrorState message={proposal.error.message} onRetry={() => { void order.refetch(); void proposal.refetch(); }} />
            : <Skeleton className="h-24" />)}
          {plan && (
            <>
              {possible.in_full ? (
                <p className="rounded-md bg-surface-muted p-3 text-sm">
                  The order stops. {plan.amount_kobo > 0 ? <>Everything goes back to whoever paid it: <strong>{formatNaira(plan.amount_kobo)}</strong>.</> : "Nothing is left to give back."}
                </p>
              ) : (
                <Field label="Amount (₦)" htmlFor="refund-amount" error={wrong} hint={
                  amount !== null && kobo !== plan.amount_kobo ? `The refund rules say ${formatNaira(plan.amount_kobo)}.`
                    : plan.amount_kobo > 0 ? `This is what the refund rules say. At most ${formatNaira(most)} can go back.`
                      : `The refund rules give nothing back for this. You can enter an amount, at most ${formatNaira(most)}.`
                }>
                  <Input id="refund-amount" type="number" inputMode="decimal" min={0} step="any" value={amount ?? plan.amount_kobo / 100}
                    aria-invalid={!!wrong} onChange={(e) => setAmount(e.target.value)} />
                </Field>
              )}
              {!noShop && (
                <Field label="Who bears it" htmlFor="refund-bearer" hint={who === plan.liability ? undefined : `The refund rules say: ${BEARER[plan.liability] ?? plan.liability}.`}>
                  <Select id="refund-bearer" value={who} onChange={(e) => setBearer(e.target.value as RefundPlan["liability"])}>
                    {Object.entries(BEARER).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
                  </Select>
                </Field>
              )}
              {/* Both are what the rules make of it: they say nothing about an amount or a bearer that somebody chose. */}
              {(possible.in_full || kobo === plan.amount_kobo) && inParts(plan.parts) && <p className="text-sm text-muted">{inParts(plan.parts)}</p>}
              {paidAllTheSame(who === plan.liability ? plan : { rider_kobo: plan.rider_kobo }).map((line) => <p key={line} className="text-sm">{line}</p>)}
            </>
          )}
          <Field label={ask.label} htmlFor="refund-words" hint={ask.hint}>
            <Textarea id="refund-words" value={text} maxLength={ask.most ?? 500} onChange={(e) => setText(e.target.value)} />
          </Field>
          {children}
          <p className="text-sm text-muted">Somebody who looks after the money has to agree before anything goes back.</p>
          <Refused error={send.error} />
        </fieldset>
      )}
    </Dialog>
  );
}

/** Which things of the order it is about, and how many of each. */
function Things({ lines, chosen, onChoose }: {
  lines: RefundProposal["lines"]; chosen: RefundLine[]; onChoose: (line: number, quantity: number) => void;
}) {
  return (
    <fieldset className="min-w-0">
      <legend className="text-sm font-semibold">Which things?</legend>
      {lines.map((l) => {
        const quantity = chosen.find((t) => t.line === l.line)?.quantity ?? 0;
        return (
          <div key={l.line} className="flex items-center gap-3 border-b border-border py-1 last:border-0">
            <label className="flex min-h-11 min-w-0 flex-1 items-center gap-3 text-sm">
              <input type="checkbox" className="size-5 shrink-0 accent-primary" checked={quantity > 0} disabled={!l.left}
                onChange={(e) => onChoose(l.line, e.target.checked ? 1 : 0)} />
              <span className="min-w-0 break-words">
                {l.quantity} × {l.name} <span className="text-muted">{formatNaira(l.paid_kobo)}</span>
                {l.left < l.quantity && <span className="block text-xs text-muted">{l.left ? `${l.left} can still be refunded` : "Refunded already"}</span>}
              </span>
            </label>
            {quantity > 0 && l.left > 1 && (
              <span className="w-20 shrink-0">
                <Select aria-label={`How many of ${l.name}`} value={quantity} onChange={(e) => onChoose(l.line, Number(e.target.value))}>
                  {Array.from({ length: l.left }, (_, i) => <option key={i} value={i + 1}>{i + 1}</option>)}
                </Select>
              </span>
            )}
          </div>
        );
      })}
    </fieldset>
  );
}
