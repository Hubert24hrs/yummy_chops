"use client";

import type { Order } from "@gudmeal/api-client";
import { Button, Field, Textarea } from "@gudmeal/ui";
import { useState, type ReactNode } from "react";
import { Dialog } from "@/components/dialog";
import { shopWords } from "@/lib/words";

interface DialogProps { order: Order; busy: boolean; error: string | null; onClose: () => void }

function Problem({ children }: { children: ReactNode }) {
  return children ? <p role="alert" className="text-sm font-semibold text-danger">{children}</p> : null;
}

/** The longest reason that the server takes. */
const MOST_LETTERS = 300;

/** "Dodo is sold out", "Jollof rice, Dodo and Chapman are sold out", or "9 items are sold out" when the names are too long. */
function soldOutReason(names: string[], soldOut: string): string {
  if (names.length < 2) return names.length ? `${names[0]} is ${soldOut}` : "";
  const all = `${names.slice(0, -1).join(", ")} and ${names.at(-1)} are ${soldOut}`;
  return all.length <= MOST_LETTERS ? all : `${names.length} items are ${soldOut}`;
}

/** The shop can't make the order: when it comes in ("Reject"), or once it was accepted. What is sold out can be ticked. */
export function CallOffDialog({ order, busy, error, onClose, onCallOff }: DialogProps & {
  onCallOff: (reason: string, soldOut: string[]) => void;
}) {
  const words = shopWords(order.vertical);
  const items = [...new Map(order.lines.map((line) => [line.item_id, line.name]))]; // one item can be on several lines
  const [soldOut, setSoldOut] = useState<string[]>([]);
  const [typed, setTyped] = useState<string | null>(null);
  const names = items.filter(([id]) => soldOut.includes(id)).map(([, name]) => name);
  const reason = typed ?? soldOutReason(names, words.soldOut.toLowerCase());
  const isNew = !order.accepted_at;
  return (
    <Dialog onClose={onClose} title={isNew ? `Reject #${order.short_code}?` : `Can't fulfil #${order.short_code}?`} footer={
      <div className="flex flex-wrap justify-end gap-2">
        <Button variant="ghost" className="min-h-11" onClick={onClose}>Keep the order</Button>
        <Button variant="danger" className="min-h-11" loading={busy} disabled={reason.trim().length < 3}
          onClick={() => onCallOff(reason.trim(), soldOut)}>{isNew ? "Reject and refund" : "Cancel and refund"}</Button>
      </div>
    }>
      <div className="space-y-4">
        <p className="text-sm">The customer gets all the money back.</p>
        <fieldset className="min-w-0">
          <legend className="text-sm font-semibold">{words.soldOut}?</legend>
          <p className="text-xs text-muted">What you tick is switched off on your {words.list}, so nobody else can order it.</p>
          {items.map(([id, name]) => (
            <label key={id} className="flex min-h-11 cursor-pointer items-center gap-3 text-sm">
              <input type="checkbox" className="size-5 shrink-0 accent-primary" checked={soldOut.includes(id)}
                onChange={(e) => setSoldOut(e.target.checked ? [...soldOut, id] : soldOut.filter((x) => x !== id))} />
              <span className="min-w-0 break-words">{name}</span>
            </label>
          ))}
        </fieldset>
        <Field label="Why?" htmlFor={`why-${order.id}`} hint="The customer reads this.">
          <Textarea id={`why-${order.id}`} value={reason} maxLength={MOST_LETTERS} placeholder="For example: we have no power" onChange={(e) => setTyped(e.target.value)} />
        </Field>
        <Problem>{error}</Problem>
      </div>
    </Dialog>
  );
}

const MORE_MINUTES = [5, 10, 15, 20, 30];

export function MoreTimeDialog({ order, busy, error, onClose, onAdd }: DialogProps & { onAdd: (minutes: number, readyBy: Order["ready_by"]) => void }) {
  // As it was when somebody asked: if the answer gets lost, the server sees at the next press that the time was added.
  const [readyBy] = useState(order.ready_by);
  return (
    <Dialog onClose={onClose} title={`More time for #${order.short_code}`}>
      <div className="space-y-4">
        <p className="text-sm">How much longer do you need? We tell the customer{order.rider_id ? " and the rider" : ""} the new time.</p>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
          {MORE_MINUTES.map((minutes) => (
            <Button key={minutes} variant="outline" className="min-h-11" disabled={busy} onClick={() => onAdd(minutes, readyBy)}>{minutes} minutes</Button>
          ))}
        </div>
        <Problem>{error}</Problem>
      </div>
    </Dialog>
  );
}

/** Asked before "Ready" when some items were not ticked. */
export function NotTickedDialog({ order, ticked, busy, error, onClose, onReady }: DialogProps & { ticked: number[]; onReady: () => void }) {
  return (
    <Dialog onClose={onClose} title="Not everything is ticked" footer={
      <div className="flex flex-wrap justify-end gap-2">
        <Button variant="ghost" className="min-h-11" onClick={onClose}>Go back</Button>
        <Button variant="secondary" className="min-h-11" loading={busy} onClick={onReady}>It is all in, mark ready</Button>
      </div>
    }>
      <div className="space-y-3 text-sm">
        <p>Please check that these are in order #{order.short_code}:</p>
        <ul className="list-disc space-y-1 pl-5 font-semibold">
          {order.lines.map((line, i) => !ticked.includes(i) && <li key={i}>{line.quantity}× {line.name}</li>)}
        </ul>
        <Problem>{error}</Problem>
      </div>
    </Dialog>
  );
}
