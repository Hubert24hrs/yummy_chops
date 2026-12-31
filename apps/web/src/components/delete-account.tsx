"use client";

import { ApiError } from "@gudmeal/api-client";
import { Button, Card } from "@gudmeal/ui";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useAgentsApi, useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";

const LINK = "inline-flex min-h-11 items-center font-semibold text-primary underline";

/** "Delete my account" on the account page (Google Play's account deletion rule; ADR-0035). Two steps: the person
 * reads what goes and what stays, then confirms. On success they are signed out. */
export function DeleteAccount() {
  const api = useApi();
  const agents = useAgentsApi();
  const { signOut } = useAuth();
  const router = useRouter();
  const [step, setStep] = useState<"idle" | "confirm" | "deleting">("idle");
  const [problem, setProblem] = useState<{ text: string; refused: boolean } | null>(null);

  const confirm = async () => {
    setStep("deleting");
    setProblem(null);
    try {
      // Asked first, so someone who has to keep the account for now keeps their chats too. (An API from before this
      // check answers 404: deleting itself then says no.)
      await api.me.checkAccountDeletion().catch((e: unknown) => {
        if (!(e instanceof ApiError && e.status === 404)) throw e;
      });
      // Conversations with Yummy live in the assistant's own service. Without an answer from there it goes on: our server asks
      // for it as well, until it is done.
      await agents.deleteAllThreads().catch(() => undefined);
      await api.me.deleteAccount();
      await signOut().catch(() => undefined);
      // Signing out turns the visitor into a guest and this card away with the account: another page says it is done.
      router.replace("/delete-account?deleted=1");
    } catch (e) {
      setStep("confirm");
      setProblem({
        text: e instanceof ApiError && e.message ? e.message : "We couldn't delete your account. Please try again.",
        refused: e instanceof ApiError && e.status === 409, // something is still open: the API says what
      });
    }
  };

  return (
    <Card className="space-y-3 p-5 text-sm">
      <h2 className="font-semibold">Delete my account</h2>
      {step === "idle" ? (
        <>
          <p className="text-muted">Close your Yummy Chops account and erase your personal details.</p>
          <Button variant="outline" size="sm" className="min-h-11" onClick={() => setStep("confirm")}>Delete my account</Button>
        </>
      ) : (
        <>
          <p className="font-medium">Are you sure? This cannot be undone.</p>
          <ul className="list-disc space-y-1 pl-5 text-muted">
            <li>We erase your name, phone, email, saved addresses, favourites, saved receipts, notices, devices, your chats with Yummy, and what you wrote to our team with your photos.</li>
            <li>We keep the record of past orders and payments, without your name, phone or address, because the law requires it for accounts and tax.</li>
            <li>You will be signed out, and you cannot sign in to this account again.</li>
          </ul>
          <p className="text-muted">
            Orders, group orders and refunds that are not finished yet must be finished first.{" "}
            <Link href="/delete-account" className="font-semibold text-primary">More about deleting your account</Link>
          </p>
          {problem && (
            <div>
              <p role="alert" className="text-danger">{problem.text}</p>
              {problem.refused && (
                <p className="flex flex-wrap gap-x-5">
                  <Link href="/orders" className={LINK}>My orders</Link>
                  <Link href="/support/new" className={LINK}>Write to us</Link>
                </p>
              )}
            </div>
          )}
          <div className="flex flex-wrap gap-2">
            <Button variant="danger" size="sm" className="min-h-11" onClick={confirm} loading={step === "deleting"}>Yes, delete my account</Button>
            <Button variant="ghost" size="sm" className="min-h-11" onClick={() => { setStep("idle"); setProblem(null); }} disabled={step === "deleting"}>Keep my account</Button>
          </div>
        </>
      )}
    </Card>
  );
}
