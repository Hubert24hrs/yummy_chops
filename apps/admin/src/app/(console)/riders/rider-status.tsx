"use client";

import type { RiderProfile } from "@gudmeal/api-client";
import { Badge } from "@gudmeal/ui";
import Link from "next/link";
import { ReasonButton } from "@/components/reason-button";
import { useApi } from "@/lib/api";
import { useCan } from "@/lib/can";

export function RiderStatus({ status }: { status: string }) {
  if (status === "active") return <Badge tone="success">Active</Badge>;
  return status === "suspended" ? <Badge tone="danger">Suspended</Badge> : <Badge tone="warning">Not verified yet</Badge>;
}

/** What they have to do right now, in words; null for nothing. */
export const ordersNow = ({ active_order_ids: { length } }: RiderProfile): string | null => (length === 0 ? null : length === 1 ? "1 order now" : `${length} orders now`);

/** To the photo of a rider's ID card, and what was decided about it. */
export function IdCardLink({ uid, name, children }: { uid: string; name: string; children: string }) {
  const can = useCan();
  return can("applications:review") && (
    <Link href={`/rider-kyc?rider=${encodeURIComponent(uid)}`} aria-label={`${children}: ${name}`} className="inline-flex min-h-11 items-center text-sm font-semibold text-primary-strong">{children}</Link>
  );
}

/** Suspends a rider, or ends that. One whose ID card is not verified goes on under Rider KYC: whoever waited for that when
 * they were suspended waits for it again afterwards, so what they are now is read again after each step. */
export function RiderStep({ uid, name, status }: { uid: string; name: string; status: string }) {
  const api = useApi();
  // Each has its own key: when a colleague was faster, an open question goes away and never becomes the opposite one.
  return (
    <div tabIndex={-1} className="space-y-2 outline-none">
      {status === "active" ? (
        <ReasonButton key="suspend" label="Suspend" about={name} title={`Suspend ${name}?`} action="Suspend them" danger
          send={(reason) => api.admin.setRiderStatus(uid, "suspended", reason)}>
          <p>They go offline and can&apos;t take jobs any more. Orders that they have not collected yet go to another rider.</p>
          <p>If they carry an order now, our team gets an alert about it.</p>
          <p>They get a message that they are suspended, without the reason.</p>
        </ReasonButton>
      ) : status === "suspended" ? (
        <ReasonButton key="end" label="End the suspension" about={name} variant="primary" title={`End the suspension of ${name}?`} action="End it"
          send={(reason) => api.admin.setRiderStatus(uid, "active", reason)}>
          <p>They can go online and take jobs again.</p>
          <p>If they were still waiting for the check of their ID card, that comes first, under Rider KYC.</p>
        </ReasonButton>
      ) : <IdCardLink uid={uid} name={name}>Check the ID card</IdCardLink>}
    </div>
  );
}
