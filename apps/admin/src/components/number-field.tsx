"use client";

import { Field, Input } from "@gudmeal/ui";
import { useId } from "react";

/** A number of the settings. One that somebody emptied is NaN and never a 0 that nobody typed: the field asks for it, and nothing
 * can be saved until it is there (`allThere`). A 0 can be typed. */
export function NumberField({ label, about, value, step, min = 0, max, onChange }: {
  label: string;
  /** What it is about, where a page has several of these: screen readers hear it after the label. */
  about?: string;
  value: number; step?: number; min?: number; max?: number; onChange: (value: number) => void;
}) {
  const id = useId();
  const missing = Number.isNaN(value);
  return (
    <Field label={label} htmlFor={id} error={missing ? "Enter a number" : undefined}>
      <Input id={id} type="number" min={min} max={max} step={step} aria-label={about && `${label}: ${about}`} aria-invalid={missing}
        value={missing ? "" : value} onChange={(e) => onChange(e.target.value === "" ? NaN : Number(e.target.value))} />
    </Field>
  );
}

/** Whether no number of these settings is missing, however deep it is in them. */
export function allThere(settings: unknown): boolean {
  if (typeof settings === "number") return !Number.isNaN(settings);
  return typeof settings !== "object" || settings === null || Object.values(settings).every(allThere);
}

/** Beside a button that is switched off because a number is missing: the field can be far above it. */
export function NumberMissing() {
  return <p className="text-sm font-semibold text-danger">A field is empty. Enter a number there first.</p>;
}
