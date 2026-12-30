"use client";

import { Button, Textarea, cn } from "@gudmeal/ui";
import { useState } from "react";
import { LONG_LABEL } from "@/components/order-parts";
import { Sheet } from "@/components/sheet";

/** Our team reads the reason as it is here. */
const REASONS = {
  order: ["Ordered by mistake", "It takes too long", "I want to change my order", "Wrong address or phone number"],
  booking: ["Booked by mistake", "It takes too long", "I want to change the booking", "I don't need to send it any more"],
};
const OTHER = "Something else";

/**
 * "Cancel order", asking first as the app does: cancelling cannot be undone, and a paid order is refunded at once. It also
 * asks why, and takes no answer for an answer.
 * `label`: other words on the button; `thing`: packages are booked, not ordered; `money`: what happens to it, when it is paid.
 */
export function CancelOrderButton({ shortCode, onConfirm, pending, money, thing = "order", label = `Cancel ${thing}` }: {
  shortCode: string; onConfirm: (reason?: string) => void; pending: boolean; money?: string | null; thing?: "order" | "booking"; label?: string;
}) {
  const [asking, setAsking] = useState(false);
  const [reason, setReason] = useState<string | null>(null);
  const [words, setWords] = useState("");
  const size = cn("min-h-12", LONG_LABEL);

  function ask() {
    setReason(null);
    setWords("");
    setAsking(true);
  }
  function confirm() {
    setAsking(false);
    onConfirm((reason === OTHER ? words.trim() : reason) || undefined);
  }

  return (
    <>
      <Button variant="outline" block className={cn("min-h-11", LONG_LABEL)} onClick={ask} loading={pending}>{label}</Button>
      {asking && (
        <Sheet open onClose={() => setAsking(false)} title={`Cancel this ${thing}?`} footer={
          <>
            <Button variant="danger" block size="lg" className={size} onClick={confirm}>Yes, cancel it</Button>
            <Button variant="ghost" block size="lg" className={size} onClick={() => setAsking(false)}>Keep my {thing}</Button>
          </>
        }>
          <div className="space-y-4 text-sm">
            <p>{thing === "order" ? "Order" : "Booking"} #{shortCode} will be cancelled{money && `, and ${money}`}. This cannot be undone.</p>
            <fieldset>
              <legend className="mb-1 font-semibold">Why? You don&apos;t have to say.</legend>
              {[...REASONS[thing], OTHER].map((r) => (
                <label key={r} className="flex min-h-11 cursor-pointer items-center gap-3 py-1">
                  <input type="radio" name="cancel-reason" className="size-5 shrink-0 accent-primary" checked={reason === r} onChange={() => setReason(r)} />
                  {r}
                </label>
              ))}
              {reason === OTHER && (
                <Textarea aria-label="Why are you cancelling?" value={words} maxLength={300} onChange={(e) => setWords(e.target.value)}
                  placeholder="Tell us in a few words" />
              )}
            </fieldset>
          </div>
        </Sheet>
      )}
    </>
  );
}
