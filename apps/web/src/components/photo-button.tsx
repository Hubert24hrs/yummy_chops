"use client";

import { cn } from "@gudmeal/ui";
import { Camera } from "lucide-react";

/** Opens the camera or the gallery of a phone, or the files of a computer. */
export function PhotoButton({ label, disabled, multiple, onChoose }: {
  label: string; disabled?: boolean; multiple?: boolean; onChoose: (photos: File[]) => void;
}) {
  return (
    <label className={cn("inline-flex min-h-11 cursor-pointer items-center gap-2 rounded-full border border-border bg-surface px-4 py-2 text-sm font-semibold hover:bg-surface-muted has-focus-visible:ring-2 has-focus-visible:ring-primary",
      disabled && "cursor-not-allowed opacity-60")}>
      <Camera className="size-4 shrink-0" aria-hidden="true" /> {label}
      <input type="file" accept="image/*" multiple={multiple} disabled={disabled} className="sr-only"
        onChange={(e) => { const photos = Array.from(e.target.files ?? []); e.target.value = ""; onChoose(photos); }} />
    </label>
  );
}
