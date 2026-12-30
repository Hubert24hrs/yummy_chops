"use client";

import type { IfUnavailable } from "@gudmeal/api-client";
import { useId } from "react";

export const CHOICES: { value: IfUnavailable; label: string; note?: string }[] = [
  { value: "ask", label: "Ask me", note: "We message you. If you don't answer in time, we take it off and refund it." },
  { value: "remove", label: "Take it off and refund me" },
  { value: "cancel", label: "Cancel the whole order" },
];

/**
 * What happens when the shop runs out of something after it took the order (ADR-0046). `value`: what counts now, as the
 * server says it. `heading` and `className` make its title one of the titles of the page.
 */
export function IfUnavailableChoice({ value, onChange, disabled, heading: Heading, className, note }: {
  value: IfUnavailable; onChange: (value: IfUnavailable) => void; disabled?: boolean; heading: "h2" | "h3"; className: string;
  /** For whom it counts, when that is not only the reader. */
  note?: string;
}) {
  const name = useId();
  return (
    <fieldset className="min-w-0">
      <legend><Heading className={className}>If something is sold out</Heading></legend>
      {note && <p className="text-sm text-muted">{note}</p>}
      <div className="mt-3 divide-y divide-border rounded-2xl border border-border">
        {CHOICES.map((c) => (
          <label key={c.value} className="flex min-h-11 cursor-pointer items-start gap-3 px-4 py-3">
            <input type="radio" name={name} checked={value === c.value} disabled={disabled} onChange={() => onChange(c.value)}
              aria-describedby={c.note && `${name}-${c.value}`} aria-label={c.label} className="mt-0.5 size-5 shrink-0 accent-primary" />
            <span className="min-w-0">
              <span className="block font-semibold">{c.label}</span>
              {c.note && <span id={`${name}-${c.value}`} className="block text-sm text-muted">{c.note}</span>}
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}
