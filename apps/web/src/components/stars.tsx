"use client";

import { cn } from "@gudmeal/ui";
import { Star } from "lucide-react";

/** One to five stars to choose; 0 while nothing is chosen. */
export function Stars({ value, onChange, label }: { value: number; onChange: (stars: number) => void; label: string }) {
  return (
    <div className="flex" role="radiogroup" aria-label={label}>
      {[1, 2, 3, 4, 5].map((n) => (
        <button key={n} type="button" role="radio" aria-checked={value === n} aria-label={n === 1 ? "1 star" : `${n} stars`} onClick={() => onChange(n)}
          className="grid h-11 min-w-0 max-w-11 flex-1 place-items-center rounded-full">
          <Star className={cn("size-7 max-w-full", n <= value ? "fill-accent text-accent" : "text-border")} aria-hidden="true" />
        </button>
      ))}
    </div>
  );
}
