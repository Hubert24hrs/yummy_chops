"use client";

import { formatWhen, type Order } from "@gudmeal/api-client";
import { Button, Card, Field, Input, Textarea, cn } from "@gudmeal/ui";
import { useQueryClient } from "@tanstack/react-query";
import { Star } from "lucide-react";
import { useState } from "react";
import { LONG_LABEL } from "@/components/order-parts";
import { Sheet } from "@/components/sheet";
import { useApi } from "@/lib/api";
import { INVALID_PHONE, normaliseNigerianPhone } from "@/lib/contact-phone";
import { useAction, useOrderAction } from "@/lib/order-actions";
import { isPackage } from "@/lib/orders";

function Problem({ error }: { error: Error | null }) {
  return error && <p role="alert" className="text-sm text-danger">{error.message}</p>;
}

type Change = { instructions?: string; contact_phone?: string };

/** How the rider finds the door. The customer can change it while the server allows it, and the rider hears of it. */
export function DeliveryInstructions({ order: o }: { order: Order }) {
  const api = useApi();
  const [open, setOpen] = useState(false);
  const save = useOrderAction(o.id, (change: Change) => api.orders.updateInstructions(o.id, change), () => setOpen(false));
  const address = o.delivery_address;
  return (
    <>
      {o.actions?.edit_instructions && address && (
        <Card className="space-y-2 p-5 text-sm">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="min-w-min flex-1 basis-0 text-base font-semibold">Delivery instructions</h2>
            <Button variant="outline" className="min-h-11" aria-label="Change the delivery instructions" onClick={() => { save.reset(); setOpen(true); }}>
              Change
            </Button>
          </div>
          <p className={cn("whitespace-pre-line break-words", !address.instructions && "text-muted")}>
            {address.instructions || "None yet. A gate code, a landmark or the floor helps the rider."}
          </p>
          {address.contact_phone && <p className="text-muted">The rider calls {address.contact_phone}</p>}
          {save.isSuccess && <p role="status" className="font-semibold text-secondary">Saved</p>}
        </Card>
      )}
      {open ? <InstructionsSheet order={o} save={save} onClose={() => setOpen(false)} /> : <Problem error={save.error} />}
    </>
  );
}

function InstructionsSheet({ order, save, onClose }: {
  order: Order; save: { mutate: (change: Change) => void; isPending: boolean; error: Error | null }; onClose: () => void;
}) {
  // As it was when the sheet opened: the page keeps reading the order, and that must not change what is being typed.
  const [before] = useState({ instructions: order.delivery_address?.instructions ?? "", phone: order.delivery_address?.contact_phone ?? "" });
  const [instructions, setInstructions] = useState(before.instructions);
  const [phone, setPhone] = useState(before.phone);
  const [wrongPhone, setWrongPhone] = useState(false);

  function submit() {
    const change: Change = {};
    if (instructions.trim() !== before.instructions.trim()) change.instructions = instructions.trim();
    if (phone.trim() !== before.phone) {
      const number = normaliseNigerianPhone(phone);
      setWrongPhone(!number);
      if (!number) return;
      if (number !== before.phone) change.contact_phone = number;
    }
    if (Object.keys(change).length > 0) save.mutate(change);
    else onClose();
  }

  return (
    <Sheet open onClose={onClose} title="Instructions for the rider"
      footer={<Button block size="lg" loading={save.isPending} onClick={submit}>Save</Button>}>
      <div className="space-y-4">
        <Field label="Delivery instructions" htmlFor="order-instructions">
          <Textarea id="order-instructions" value={instructions} maxLength={300} onChange={(e) => setInstructions(e.target.value)}
            placeholder="Gate code, landmark, floor…" />
        </Field>
        <Field label={order.parcel ? "Recipient's phone number" : "Phone number"} htmlFor="order-phone"
          hint={order.parcel ? "The rider calls this number at the drop-off." : "The rider calls this number about your order."}
          error={wrongPhone ? INVALID_PHONE : undefined}>
          <Input id="order-phone" value={phone} onChange={(e) => { setPhone(e.target.value); setWrongPhone(false); }} placeholder="0803 000 0000"
            inputMode="tel" autoComplete={order.parcel ? "off" : "tel"} maxLength={20} />
        </Field>
        <Problem error={save.error} />
      </div>
    </Sheet>
  );
}

/**
 * "I did not receive this order". It asks for a clear yes and for what happened, because it stops the order until the team
 * has looked into it. The question stays open until the server has answered.
 */
export function NotReceived({ order: o }: { order: Order }) {
  const api = useApi();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [empty, setEmpty] = useState(false);
  const tell = useOrderAction(o.id, (why: string) => api.orders.dispute(o.id, why), () => setOpen(false));
  const forSomeoneElse = isPackage(o);

  function confirm() {
    setEmpty(!reason.trim());
    if (reason.trim()) tell.mutate(reason.trim());
  }

  return (
    <>
      {o.actions?.not_received && (
        <div className="space-y-1">
          <Button variant="outline" block className={cn("min-h-11", LONG_LABEL)} onClick={() => { tell.reset(); setOpen(true); }}>
            {forSomeoneElse ? "My package did not arrive" : "I did not receive this order"}
          </Button>
          {o.dispute_until && <p className="text-center text-xs text-muted">You can tell us until {formatWhen(o.dispute_until)}</p>}
        </div>
      )}
      {open ? (
        <Sheet open onClose={() => setOpen(false)} title={forSomeoneElse ? "Your package did not arrive?" : "You did not receive this order?"}
          footer={
            <>
              <Button variant="danger" block size="lg" className={cn("min-h-12", LONG_LABEL)} loading={tell.isPending} onClick={confirm}>
                Yes, it did not arrive
              </Button>
              <Button variant="ghost" block size="lg" onClick={() => setOpen(false)}>Go back</Button>
            </>
          }>
          <div className="space-y-4">
            <p className="text-sm">
              {forSomeoneElse
                ? "Please ask the recipient and the people around them first. If nobody has it, tell us and our team will look into it."
                : "Please ask around first: a neighbour, the gate or the reception may have it. If nobody does, tell us and our team will look into it."}
            </p>
            <Field label="What happened?" htmlFor="not-received" error={empty ? "Tell us in a few words what happened" : undefined}>
              <Textarea id="not-received" value={reason} maxLength={500} onChange={(e) => { setReason(e.target.value); setEmpty(false); }}
                placeholder="e.g. nobody called and nothing came" />
            </Field>
            <Problem error={tell.error} />
          </div>
        </Sheet>
      ) : <Problem error={tell.error} />}
    </>
  );
}

export function ReviewForm({ order: o }: { order: Order }) {
  const api = useApi();
  const qc = useQueryClient();
  const [rating, setRating] = useState(5);
  const [comment, setComment] = useState("");
  const review = useAction({
    mutationFn: () => api.orders.review(o.id, {
      food_rating: rating, delivery_rating: o.fulfillment === "delivery" ? rating : undefined, comment: comment.trim() || undefined,
    }),
    onSettled: () => { void qc.invalidateQueries({ queryKey: ["order", o.id] }); },
  });
  if (review.isSuccess) return <p role="status" className="text-sm font-semibold text-secondary">Thank you for your review.</p>;
  return (
    <>
      {o.actions?.review && (
        <Card className="space-y-3 p-5">
          <h2 className="font-semibold">How was it?</h2>
          <div className="flex" role="radiogroup" aria-label="Rating">
            {[1, 2, 3, 4, 5].map((n) => (
              <button key={n} type="button" role="radio" aria-checked={rating === n} aria-label={n === 1 ? "1 star" : `${n} stars`} onClick={() => setRating(n)}
                className="grid h-11 min-w-0 max-w-11 flex-1 place-items-center rounded-full">
                <Star className={cn("size-7 max-w-full", n <= rating ? "fill-accent text-accent" : "text-border")} aria-hidden="true" />
              </button>
            ))}
          </div>
          <Textarea aria-label="Your review" value={comment} onChange={(e) => setComment(e.target.value)} maxLength={1000}
            placeholder={isPackage(o) ? "Tell us how it went (optional)" : "Tell others what you loved (optional)"} />
          <Button className="min-h-11" onClick={() => review.mutate()} loading={review.isPending}>Submit review</Button>
        </Card>
      )}
      <Problem error={review.error} />
    </>
  );
}
