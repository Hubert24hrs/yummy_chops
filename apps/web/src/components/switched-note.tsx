"use client";

import { X } from "lucide-react";
import Link from "next/link";
import { useAuth } from "@/lib/auth";

/** Shown once a guest has signed in to an account that they already had: the guest's own things can't come along. */
export function SwitchedNote() {
  const { leftGuest, closeLeftGuest } = useAuth();
  if (!leftGuest) return null;
  return (
    <div role="status" className="border-b border-accent bg-accent-soft">
      <div className="container-page flex items-start gap-3 py-1 text-sm">
        <p className="min-w-0 flex-1 py-2">
          You already had an account, so you are signed in to it. Your cart is still here. Orders from before stay with the
          guest: <Link href="/support" className="font-semibold text-primary underline">write to customer care</Link> if you need them.
        </p>
        <button type="button" aria-label="Close" onClick={closeLeftGuest} className="grid size-11 shrink-0 place-items-center rounded-full hover:bg-surface">
          <X className="size-5" aria-hidden="true" />
        </button>
      </div>
    </div>
  );
}
