"use client";

import { ApiError } from "@gudmeal/api-client";
import { Button, Card } from "@gudmeal/ui";
import Link from "next/link";
import { useState } from "react";
import { useAgentsApi, useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";

/** "Delete my account" on the account page (Google Play's account deletion rule; ADR-0035). Two steps: the person
 * reads what goes and what stays, then confirms. On success they are signed out. */
export function DeleteAccount() {
  const api = useApi();
  const agents = useAgentsApi();
  const { signOut } = useAuth();
  const [step, setStep] = useState<"idle" | "confirm" | "deleting" | "done">("idle");
  const [error, setError] = useState<string | null>(null);

  const confirm = async () => {
    setStep("deleting");
    setError(null);
    try {
      // Conversations with Yummy live in the assistant's own service; a failure there must not block the rest.
      await agents.deleteAllThreads().catch(() => undefined);
      await api.me.deleteAccount();
      setStep("done");
      await signOut().catch(() => undefined);
    } catch (e) {
      setStep("confirm");
      setError(e instanceof ApiError && e.message ? e.message : "We couldn't delete your account. Please try again.");
    }
  };

  if (step === "done") {
    return (
      <Card className="space-y-2 p-5 text-sm" role="status">
        <h2 className="font-semibold">Your account has been deleted</h2>
        <p className="text-muted">
          Your profile, addresses and saved details are gone. We keep the record of past orders and payments, without
          your name, phone or address, for as long as the law requires for accounts and tax.
        </p>
      </Card>
    );
  }

  return (
    <Card className="space-y-3 p-5 text-sm">
      <h2 className="font-semibold">Delete my account</h2>
      {step === "idle" ? (
        <>
          <p className="text-muted">Close your Yummy Chops account and erase your personal details.</p>
          <Button variant="outline" size="sm" onClick={() => setStep("confirm")}>Delete my account</Button>
        </>
      ) : (
        <>
          <p className="font-medium">Are you sure? This cannot be undone.</p>
          <ul className="list-disc space-y-1 pl-5 text-muted">
            <li>We erase your name, phone, email, saved addresses, favourites, saved receipts, notifications, devices and your chats with Yummy.</li>
            <li>We keep the record of past orders and payments, without your name, phone or address, because the law requires it for accounts and tax.</li>
            <li>You will be signed out, and you cannot sign in to this account again.</li>
          </ul>
          <p className="text-muted">
            Orders still on the way, or money in your wallet, must be settled first.{" "}
            <Link href="/delete-account" className="font-semibold text-primary">More about deleting your account</Link>
          </p>
          {error && <p role="alert" className="text-danger">{error}</p>}
          <div className="flex flex-wrap gap-2">
            <Button variant="danger" size="sm" onClick={confirm} loading={step === "deleting"}>Yes, delete my account</Button>
            <Button variant="ghost" size="sm" onClick={() => { setStep("idle"); setError(null); }} disabled={step === "deleting"}>Keep my account</Button>
          </div>
        </>
      )}
    </Card>
  );
}
