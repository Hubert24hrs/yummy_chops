"use client";

import { EmptyState } from "@gudmeal/ui";
import Link from "next/link";
import { usePageName } from "@/lib/title";

export default function NotFound() {
  usePageName("Page not found");
  return (
    <EmptyState title="This page does not exist" body="The address may be wrong, or the page has another name now. Look for it in the menu."
      action={<Link href="/" className="inline-flex min-h-11 items-center font-semibold text-primary-strong">Go to the overview</Link>} />
  );
}
