"use client";

import { Card } from "@gudmeal/ui";
import { useSearchParams } from "next/navigation";

/** Shown at the top of this page right after someone deleted their account (/delete-account?deleted=1). */
export function DeletedNotice() {
  if (useSearchParams().get("deleted") !== "1") return null;
  return (
    <Card className="space-y-2 p-5" role="status">
      <h2 className="font-semibold">Your account has been deleted</h2>
      <p className="text-muted">
        Your profile, addresses and saved details are gone. We keep the record of past orders and payments, without your
        name, phone or address, for as long as the law requires for accounts and tax.
      </p>
    </Card>
  );
}
