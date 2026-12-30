"use client";

import { Button, Card, Field, ForgotPassword, FullLogo, Input } from "@gudmeal/ui";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { authErrorMessage, useAuth } from "@/lib/auth";

export default function LoginPage() {
  const { signIn, signInWithGoogle, sendPasswordReset } = useAuth();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<"password" | "google" | null>(null);

  async function enter(way: "password" | "google") {
    setBusy(way);
    setError(null);
    try {
      await (way === "google" ? signInWithGoogle() : signIn(email, password));
      router.replace("/");
    } catch (err) {
      setError(authErrorMessage(err, way === "google"));
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="grid min-h-dvh place-items-center bg-secondary-soft px-4">
      <Card className="w-full max-w-sm space-y-6 p-8">
        <div className="space-y-1 text-center">
          <FullLogo />
          <p className="text-sm font-semibold uppercase tracking-wide text-secondary">Partner</p>
        </div>
        <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); void enter("password"); }}>
          <Field label="Email" htmlFor="email"><Input id="email" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} required /></Field>
          <Field label="Password" htmlFor="pw"><Input id="pw" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required /></Field>
          {error && <p role="alert" className="text-sm text-danger">{error}</p>}
          <Button type="submit" block size="lg" loading={busy === "password"} disabled={busy !== null}>Sign in</Button>
          {/* Owners make their account on the customers' website, with an email address or with Google. */}
          <Button block size="lg" variant="outline" loading={busy === "google"} disabled={busy !== null} onClick={() => enter("google")}>Continue with Google</Button>
        </form>
        <ForgotPassword email={email} send={sendPasswordReset} />
        <p className="text-center text-xs text-muted">New business? Use “Register your business” on the Yummy Chops website.</p>
      </Card>
    </div>
  );
}
