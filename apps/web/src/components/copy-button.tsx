"use client";

import { Button } from "@gudmeal/ui";
import { Check, Copy } from "lucide-react";
import { useState } from "react";

/** Copies a number that somebody passes on. */
export function CopyButton({ text, label }: { text: string; label: string }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch { /* the browser does not allow it: the number is on the screen to copy by hand */ }
  }
  return (
    <Button variant="outline" className="min-h-11" onClick={copy}>
      {copied ? <><Check className="size-4" aria-hidden="true" /> Copied</> : <><Copy className="size-4" aria-hidden="true" /> {label}</>}
    </Button>
  );
}
