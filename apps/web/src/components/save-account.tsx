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

/**
 * For a guest. Saving the account makes this guest one, so the orders stay: with Google here, or with an e-mail address on the
 * sign-in page. Signing in to an account that is there already is something else: the orders stay with the guest (ADR-0032).
 */
export function SaveAccountButtons({ next = "/account" }: { next?: string }) {
  const to = encodeURIComponent(next);
  const link = "inline-flex min-h-11 items-center font-semibold text-primary hover:underline";
  return (
    <div className="space-y-3">
      <ProviderButtons />
      <p className="text-center text-sm"><Link href={`/login?new=1&next=${to}`} className={link}>Save it with your e-mail</Link></p>
      <div className="border-t border-border pt-3 text-center text-sm">
        <p className="text-muted">Sign in to an account you already have. Orders you placed as a guest stay with the guest.</p>
        <Link href={`/login?next=${to}`} className={link}>Other ways to sign in</Link>
      </div>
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
