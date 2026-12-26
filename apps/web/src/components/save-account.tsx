"use client";

import { Button, Card } from "@gudmeal/ui";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useRef, useState, type ReactNode } from "react";
import { APPLE_SIGN_IN, authErrorMessage, useAuth } from "@/lib/auth";
import { RequireAuth } from "./require-auth";

/**
 * Continue with Google (and Apple, once it is set up): links Google/Apple to a guest, so the account keeps its orders and
 * addresses. If that account already exists we sign in to it instead (ADR-0032), and `SwitchedNote` says so.
 */
export function ProviderButtons({ onDone }: { onDone?: () => Promise<void> }) {
  const { signInWithGoogle, signInWithApple } = useAuth();
  const started = useRef(false); // a second press can come before the button is drawn as busy
  const [busy, setBusy] = useState<"google" | "apple" | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function go(kind: "google" | "apple") {
    if (started.current) return;
    started.current = true;
    setBusy(kind);
    setError(null);
    try {
      await (kind === "google" ? signInWithGoogle() : signInWithApple());
      await onDone?.();
    } catch (e) {
      setError(authErrorMessage(e, "other"));
    } finally {
      started.current = false;
      setBusy(null);
    }
  }

  return (
    <div className="space-y-3">
      <Button block size="lg" variant="outline" loading={busy === "google"} disabled={busy !== null} onClick={() => go("google")}>
        Continue with Google
      </Button>
      {APPLE_SIGN_IN && (
        <Button block size="lg" variant="outline" loading={busy === "apple"} disabled={busy !== null} onClick={() => go("apple")}>
          Continue with Apple
        </Button>
      )}
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
    </div>
  );
}

/** For a guest who saves the account: with Google here, or in another way on the sign-in page. */
export function SaveAccountButtons({ next = "/account" }: { next?: string }) {
  return (
    <div className="space-y-1">
      <ProviderButtons />
      <p className="text-center text-sm">
        <Link href={`/login?next=${encodeURIComponent(next)}`} className="inline-flex min-h-11 items-center font-semibold text-primary hover:underline">Other ways to sign in</Link>
      </p>
    </div>
  );
}

/**
 * For pages that create something tied to a real person (rider sign-up, rider KYC, business application): the
 * account becomes their login to the Rider or Partner app, and a guest cannot sign in there. A guest is asked, inside
 * the page, to save the account first; everyone else sees the page.
 */
export function RequireSavedAccount({ children, note }: { children: ReactNode; note: string }) {
  const { isGuest } = useAuth();
  const path = usePathname() ?? "/";
  return (
    <RequireAuth>
      {isGuest ? (
        <Card className="space-y-4 p-6">
          <h2 className="font-display text-2xl">Save your account first</h2>
          <p className="text-sm text-muted">{note}</p>
          <SaveAccountButtons next={path} />
        </Card>
      ) : children}
    </RequireAuth>
  );
}
