"use client";

import { Button, Skeleton } from "@gudmeal/ui";
import { KeyRound, WifiOff } from "lucide-react";
import { useRouter } from "next/navigation";
import type { ReactNode } from "react";
import { useAuth } from "@/lib/auth";

/**
 * Shows the page once someone is signed in: a guest (signed in quietly, ADR-0032) or a saved account. Nobody is asked
 * to sign in here; while the guest sign-in runs the page shows a skeleton, and if it fails, a "Try again". Only somebody
 * whose saved account was signed out by itself is asked to sign in again.
 */
export function RequireAuth({ children }: { children: ReactNode }) {
  const { user, guestError, retryGuest, sessionEnded } = useAuth();
  if (user) return <>{children}</>;
  if (sessionEnded) return <SignInAgain />;
  if (guestError) return <CantConnect onRetry={retryGuest} />;
  return <div className="container-page space-y-3 py-10" aria-busy="true"><Skeleton className="h-10 w-1/3" /><Skeleton className="h-40" /></div>;
}

/** Their orders are with their account, and a new guest would see none of them: so this says why, and how to get back. */
export function SignInAgain() {
  const { continueAsGuest } = useAuth();
  const router = useRouter();
  return (
    <div className="container-page flex flex-col items-center gap-3 py-20 text-center" role="alert">
      <KeyRound className="size-12 text-muted" aria-hidden="true" />
      <h1 className="font-display text-3xl">Sign in again to see your orders</h1>
      <p className="max-w-md text-muted">
        Your sign-in on this device has ended. That happens after a new password, for example. Your orders are still with your
        account, and your cart is still here.
      </p>
      <Button size="lg" onClick={() => router.push(`/login?next=${encodeURIComponent(window.location.pathname + window.location.search)}`)}>
        Sign in
      </Button>
      <Button variant="ghost" className="min-h-11" onClick={continueAsGuest}>Go on as a guest</Button>
    </div>
  );
}

export function CantConnect({ onRetry }: { onRetry: () => void }) {
  return (
    <div className="container-page flex flex-col items-center gap-3 py-20 text-center" role="alert">
      <WifiOff className="size-12 text-muted" aria-hidden="true" />
      <h1 className="font-display text-3xl">We can&apos;t connect right now</h1>
      <p className="max-w-md text-muted">Check your internet connection and try again.</p>
      <Button size="lg" onClick={onRetry}>Try again</Button>
    </div>
  );
}
