"use client";

import { Dialog as SharedDialog } from "@gudmeal/ui";
import { useEffect, useRef, useState, type ComponentProps } from "react";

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
  }, [opener, around]);
  return <SharedDialog {...rest} open title={title}><div ref={inside}>{children}</div></SharedDialog>;
}
