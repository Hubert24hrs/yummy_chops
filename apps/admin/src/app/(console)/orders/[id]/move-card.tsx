"use client";

import type { DeliveryConfirmation, Order, OrderMove, OrderStatus } from "@gudmeal/api-client";
import { Button, Card, ErrorState, Field, Input, Select, Textarea } from "@gudmeal/ui";
import { useState } from "react";
import { useApi } from "@/lib/api";
import { useReadAgain, useStep } from "@/lib/step";

type How = DeliveryConfirmation["kind"];
/** How the team knows that the customer has the order, and what to write down about it. */
const HOW: Record<How, { label: string; ask: string }> = {
  code: { label: "They gave their code", ask: "The customer's code" },
  called_customer: { label: "We called them", ask: "What did they say?" },
  customer_message: { label: "They wrote to us", ask: "What did they write?" },
  photo: { label: "There is a photo", ask: "What does the photo show?" },
};
const EMPTY = { to: "" as OrderStatus | "", reason: "", how: "" as How | "", proof: "" };

/** The steps the team can take for somebody else now, as the server offers them, and what it needs to know for each. */
export function MoveCard({ order, moves }: { order: Order; moves: OrderMove[] }) {
  const api = useApi();
  const readAgain = useReadAgain();
  const [form, setForm] = useState(EMPTY);
  const set = (patch: Partial<typeof EMPTY>) => setForm((f) => ({ ...f, ...patch }));
  const move = moves.find((m) => m.to === form.to); // none any more when the order has moved on meanwhile
  const proof = form.proof.trim();
  const proven = !move?.needs_confirmation || (form.how === "code" ? proof.length > 0 : form.how !== "" && proof.length >= 5);
  const step = useStep(
    () => api.admin.transition(order.id, {
      to: move!.to,
      reason: form.reason.trim(),
      confirmation: move!.needs_confirmation && form.how ? { kind: form.how, [form.how === "code" ? "code" : "note"]: proof } : undefined,
    }),
    () => { setForm(EMPTY); return readAgain(); },
  );
  return (
    <Card className="space-y-4 p-5">
      <div>
        <h2 className="font-semibold">Take a step for somebody else</h2>
        <p className="text-sm text-muted">Every step is written to the audit log with your name and the reason.</p>
      </div>
      <Field label="Step" htmlFor="to">
        <Select id="to" value={move?.to ?? ""} disabled={step.busy} onChange={(e) => { step.clear(); setForm({ ...EMPTY, reason: form.reason, to: e.target.value as OrderStatus }); }}>
          <option value="">Choose a step…</option>
          {moves.map((m) => <option key={m.to} value={m.to}>{m.label}</option>)}
        </Select>
      </Field>
      {move?.needs_confirmation && (
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="How do you know that the customer has it?" htmlFor="how">
            <Select id="how" value={form.how} onChange={(e) => set({ how: e.target.value as How | "", proof: "" })}>
              <option value="">Choose…</option>
              {Object.entries(HOW).map(([kind, { label }]) => <option key={kind} value={kind}>{label}</option>)}
            </Select>
          </Field>
          {form.how && (
            <Field label={HOW[form.how].ask} htmlFor="proof">
              {form.how === "code"
                ? <Input id="proof" inputMode="numeric" autoComplete="off" maxLength={12} value={form.proof} onChange={(e) => set({ proof: e.target.value })} />
                : <Textarea id="proof" maxLength={500} value={form.proof} onChange={(e) => set({ proof: e.target.value })} />}
            </Field>
          )}
        </div>
      )}
      <Field label="Reason (required)" htmlFor="why"><Textarea id="why" value={form.reason} maxLength={500} onChange={(e) => set({ reason: e.target.value })} /></Field>
      {step.error && <ErrorState message={step.error.message} />}
      <Button className="min-h-11" onClick={() => step.run()} loading={step.busy} disabled={!move || form.reason.trim().length < 3 || !proven}>Apply</Button>
    </Card>
  );
}
