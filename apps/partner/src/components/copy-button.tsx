"use client";

import { Button } from "@gudmeal/ui";
import { Check, Copy } from "lucide-react";
import { useState } from "react";

/** Copies a number that somebody passes on. */
export function CopyButton({ text, label }: { text: string; label: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch { /* the browser blocked the clipboard: the number is on screen to copy by hand */ }
  };
  return (
    <Button variant="outline" className="min-h-11" onClick={copy}>
      {copied ? <><Check className="size-4" aria-hidden="true" /> Copied</> : <><Copy className="size-4" aria-hidden="true" /> {label}</>}
    </Button>
  );
}
