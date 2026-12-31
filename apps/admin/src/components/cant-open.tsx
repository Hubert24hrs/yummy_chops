"use client";

import { ApiError } from "@gudmeal/api-client";
import { ErrorState } from "@gudmeal/ui";
import Link from "next/link";

/** The page of one thing (`what`: "order", "shop") that could not be read. What does not exist is not there the second time
 * either, so then there is only the way back to the `list`. */
export function CantOpen({ what, error, list, onRetry }: { what: string; error: Error | null; list: [href: string, name: string]; onRetry: () => void }) {
  const missing = error instanceof ApiError && error.status === 404;
  return (
    <div className="space-y-3">
      <Link href={list[0]} className="inline-flex min-h-11 items-center text-sm font-semibold text-primary-strong">{list[1]}</Link>
      {missing
        ? <ErrorState title={`This ${what} does not exist`} message="The address may be wrong, or it is not there any more. Look for it in the list." />
        : <ErrorState message={error?.message ?? "Unavailable"} onRetry={onRetry} />}
    </div>
  );
}
