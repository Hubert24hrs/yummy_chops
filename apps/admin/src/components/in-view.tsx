"use client";

import { useEffect, useRef, type ReactNode } from "react";

/** What came of a step. Its button may be further down on the page, where nobody would see this. */
export function InView({ children }: { children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => box.current?.scrollIntoView?.({ block: "nearest" }), []);
  return <div ref={box}>{children}</div>;
}
