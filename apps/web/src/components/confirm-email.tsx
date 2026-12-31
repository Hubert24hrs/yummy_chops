"use client";

import { Button, Card } from "@gudmeal/ui";
import { useEffect } from "react";
import { authErrorMessage, useAuth } from "@/lib/auth";
import { useAction } from "@/lib/order-actions";

/** "Confirm your e-mail", as long as the address of an account is not confirmed. */
export function ConfirmEmail() {
  const { user, sendConfirmation, checkConfirmation } = useAuth();
  const again = useAction({ mutationFn: sendConfirmation });
  const waiting = Boolean(user?.email) && user?.emailVerified === false;

  // The link opens somewhere else, maybe on the phone: look when they are here, and when they come back.
  useEffect(() => {
    if (!waiting) return;
    const look = () => { checkConfirmation().catch(() => undefined); }; // without a connection the card just stays
    look();
    window.addEventListener("focus", look);
    return () => window.removeEventListener("focus", look);
  }, [waiting, checkConfirmation]);

  if (!waiting) return null;
  return (
    <Card className="space-y-3 p-5 text-sm">
      <h2 className="text-base font-semibold">Confirm your e-mail</h2>
      <p className="text-muted">
        Open the link in the e-mail from us to <strong className="break-words text-text">{user!.email}</strong>. Then a new password can always reach you.
      </p>
      <Button variant="outline" className="min-h-11" loading={again.isPending} onClick={() => again.mutate()}>Send the e-mail again</Button>
      {again.isSuccess && <p role="status" className="text-secondary">Sent. Open the link in it, then come back here. Look in your spam folder too.</p>}
      {again.error && (
        <p role="alert" className="text-danger">{authErrorMessage(again.error, "other", "We couldn't send the e-mail. Please try again.")}</p>
      )}
    </Card>
  );
}
