"use client";

import { Toggle } from "@gudmeal/ui";
import { useBrowserNotices } from "@/lib/browser-notices";

/** For a shop that does not keep the site open. Only there where the browser can do it. */
export function BrowserNotices() {
  const { on, turn, problem } = useBrowserNotices();
  if (on === null) return null;
  return (
    <>
      <Toggle checked={on} onChange={turn} label="Tell me on this computer when an order comes in" className="min-h-11" />
      {problem && <p role="alert" className="basis-full text-sm font-semibold text-danger">{problem}</p>}
    </>
  );
}
