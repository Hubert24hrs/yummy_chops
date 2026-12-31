"use client";

import { Button, Field, Textarea } from "@gudmeal/ui";
import { useId, useState, type ComponentProps, type ReactNode } from "react";
import { Dialog, DialogButtons, LONG_LABEL, Refused } from "@/components/dialog";
import { useReadAgain, useStep } from "@/lib/step";

/** A button for something that is kept with a reason: a dialog says what happens then (the children) and asks why, and the
 * server gets it once. Why it refused is told in the dialog, or under the button when that was closed meanwhile. */
export function ReasonButton({ label, about, offered = true, ready = true, variant = "outline", title, action, danger, why = "Reason (required)", most = 300, onOpen, send, children }: {
  label: string;
  /** Whether it can be done (still). When not, only a dialog that is open stays: it says why the server refused. */
  offered?: boolean;
  /** What it is about, where a page has several of these: screen readers hear it after the label. */
  about?: string;
  variant?: ComponentProps<typeof Button>["variant"];
  /** Whether what else the dialog asks for (in the children) can be sent; `onOpen` puts that back to how it was. */
  ready?: boolean; onOpen?: () => void;
  title: string;
  /** The button in the dialog. */
  action: string;
  danger?: boolean; why?: string; most?: number; send: (reason: string) => Promise<unknown>; children: ReactNode;
}) {
  const id = useId();
  const readAgain = useReadAgain();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  // Read again after a "no" too: often a colleague was faster, and it is something else by now.
  const step = useStep(() => send(reason.trim()), async () => { await readAgain(); setOpen(false); }, readAgain);
  return (
    <>
      {offered && (
        <Button variant={variant} className={LONG_LABEL} disabled={step.busy} aria-label={about && `${label}: ${about}`}
          onClick={() => { step.clear(); setReason(""); onOpen?.(); setOpen(true); }}>
          {label}
        </Button>
      )}
      {!open && <Refused error={step.error} />}
      {open && (
        <Dialog title={title} onClose={() => setOpen(false)} footer={
          <DialogButtons onClose={() => setOpen(false)}>
            <Button variant={danger ? "danger" : "primary"} className={LONG_LABEL} loading={step.busy} disabled={!ready || reason.trim().length < 3} onClick={() => step.run()}>{action}</Button>
          </DialogButtons>
        }>
          <div className="space-y-4">
            <div className="space-y-2 text-sm">{children}</div>
            <Field label={why} htmlFor={id} hint="Only our team reads it. It is kept with your name.">
              <Textarea id={id} value={reason} maxLength={most} disabled={step.busy} onChange={(e) => setReason(e.target.value)} />
            </Field>
            <Refused error={step.error} />
          </div>
        </Dialog>
      )}
    </>
  );
}
