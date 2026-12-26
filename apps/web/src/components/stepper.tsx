"use client";

import { cn } from "@gudmeal/ui";
import { Minus, Plus, Trash2 } from "lucide-react";

const BUTTON = "grid size-11 place-items-center rounded-full enabled:hover:bg-border disabled:cursor-not-allowed disabled:opacity-40";

/** − / number / + in a pill, from one up to `max`. With `onRemove` the − becomes a bin at one, which takes it out of the cart. */
export function Stepper({ name, value, max = Infinity, disabled, onChange, onRemove }: {
  name: string; value: number; max?: number; disabled?: boolean; onChange: (value: number) => void; onRemove?: () => void;
}) {
  return (
    <div className="flex h-11 shrink-0 items-center rounded-full bg-surface-muted">
      {value <= 1 && onRemove ? (
        <button type="button" disabled={disabled} onClick={onRemove} aria-label={`Remove ${name} from cart`} className={cn(BUTTON, "enabled:hover:text-danger")}>
          <Trash2 className="size-4" aria-hidden="true" />
        </button>
      ) : (
        <button type="button" disabled={disabled || value <= 1} onClick={() => onChange(value - 1)} aria-label={`Remove one ${name}`} className={BUTTON}>
          <Minus className="size-4" aria-hidden="true" />
        </button>
      )}
      <span className="w-6 text-center font-bold tabular-nums" aria-live="polite">{value}</span>
      <button type="button" disabled={disabled || value >= max} onClick={() => onChange(value + 1)} aria-label={`Add one ${name}`} className={BUTTON}>
        <Plus className="size-4" aria-hidden="true" />
      </button>
    </div>
  );
}
