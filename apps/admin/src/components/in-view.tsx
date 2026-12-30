"use client";

import { useEffect, useRef, type ReactNode } from "react";

/** What came of a step. Its button may be further down on the page, where nobody would see this. */
export function InView({ children }: { children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  // A block, so the effect returns nothing: Chrome's scrollIntoView returns a promise, which React would call as the
  // clean-up when the answer goes away, and an error would take the place of the whole page.
  useEffect(() => {
    box.current?.scrollIntoView?.({ block: "nearest" });
  }, []);
  return <div ref={box}>{children}</div>;
}
