"use client";

import { ApiError } from "@gudmeal/api-client";
import { Button, Dialog as SharedDialog, ErrorState } from "@gudmeal/ui";
import { useEffect, useRef, useState, type ComponentProps, type ReactNode } from "react";

/** For a button that may need two lines, with large letters or on a narrow phone; by itself it has one. */
export const LONG_LABEL = "h-auto! min-h-11 whitespace-normal! py-2";

/** The shared dialog, open for as long as it is on the page. Screen readers hear its title as its name, and when it goes
 * away the focus returns to what opened it. When that can't take it any more (switched off, or gone since then), what it
 * belonged to does: the nearest part of the page with `tabIndex={-1}`. */
export function Dialog({ title, children, ...rest }: Omit<ComponentProps<typeof SharedDialog>, "open">) {
  const inside = useRef<HTMLDivElement>(null);
  const [{ opener, around }] = useState(() => {
    const active = document.activeElement;
    return { opener: active instanceof HTMLElement ? active : null, around: active?.closest<HTMLElement>('[tabindex="-1"]') };
  });
  useEffect(() => inside.current?.closest("dialog")?.setAttribute("aria-label", title), [title]);
  useEffect(() => () => {
    opener?.focus();
    if (document.activeElement !== opener) around?.focus();
    // The page shows its new data a moment after the dialog closed, and what opened it may go with the old ones.
    setTimeout(() => { if (around?.isConnected && document.activeElement === document.body) around.focus(); });
  }, [opener, around]);
  return <SharedDialog {...rest} open title={title}><div ref={inside}>{children}</div></SharedDialog>;
}

/** Why the server did not do it, in its words. Not every "no" is a fault: somebody else has to agree, or it is too early. */
export function Refused({ error }: { error: Error | null }) {
  if (!error) return null;
  if (error instanceof ApiError && ["own_request", "still_running"].includes(error.code)) {
    return <p role="alert" className="rounded-md bg-accent-soft p-3 text-sm">{error.message}</p>;
  }
  return <ErrorState message={error.message} />;
}

/** The end of a dialog: the way out, and what it is for. */
export function DialogButtons({ onClose, close = "Cancel", children }: { onClose: () => void; close?: string; children?: ReactNode }) {
  return (
    <div className="flex flex-wrap justify-end gap-2">
      <Button variant="ghost" className="min-h-11" onClick={onClose}>{close}</Button>
      {children}
    </div>
  );
}
