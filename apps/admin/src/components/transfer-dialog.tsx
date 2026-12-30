"use client";

import { Button, Field, Input } from "@gudmeal/ui";
import { useState, type ReactNode } from "react";
import { Dialog, DialogButtons, LONG_LABEL, Refused } from "@/components/dialog";

/** A bank transfer that somebody made, for our books: its reference, and whatever else the page has to know (the children). */
export function TransferDialog({ title, action, ready = true, step, onSend, onClose, children }: {
  title: string; action: string; ready?: boolean; step: { busy: boolean; error: Error | null }; onSend: (reference: string) => void; onClose: () => void; children: ReactNode;
}) {
  const [typed, setTyped] = useState("");
  const reference = typed.trim();
  return (
    <Dialog title={title} onClose={onClose} footer={
      <DialogButtons onClose={onClose}>
        <Button className={LONG_LABEL} loading={step.busy} disabled={!ready || reference.length < 4} onClick={() => onSend(reference)}>{action}</Button>
      </DialogButtons>
    }>
      <fieldset disabled={step.busy} className="min-w-0 space-y-4">
        {children}
        <Field label="Reference of the bank transfer" htmlFor="transfer-reference" hint="At least 4 characters.">
          <Input id="transfer-reference" autoComplete="off" maxLength={120} value={typed} onChange={(e) => setTyped(e.target.value)} />
        </Field>
        <Refused error={step.error} />
      </fieldset>
    </Dialog>
  );
}
