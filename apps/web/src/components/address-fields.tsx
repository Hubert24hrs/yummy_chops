"use client";

import type { DeliveryAddress, SavedAddress } from "@gudmeal/api-client";
import { ErrorState, Field, Input } from "@gudmeal/ui";
import type { UseQueryResult } from "@tanstack/react-query";
import { addressLine, type Door } from "@/lib/address";

/** A whole address to read: its name when it has one, the way to the door, and what to do at the gate. */
export function AddressText({ address }: { address: DeliveryAddress }) {
  const line = addressLine(address);
  return (
    <span className="block min-w-0 break-words">
      <span className="block font-semibold">{address.label || line}</span>
      {address.label && <span className="block text-sm text-muted">{line}</span>}
      {address.gate && <span className="block text-sm text-muted">Gate: {address.gate}</span>}
    </span>
  );
}

/** The saved addresses could not be read. Without a word it would look as if there were none, and they would be typed again. */
export function AddressesProblem({ addresses, className }: { addresses: UseQueryResult<SavedAddress[]>; className?: string }) {
  if (!addresses.error || addresses.data) return null;
  return (
    <div className={className}>
      <ErrorState message={`We couldn't load your saved addresses. ${addresses.error.message}`} onRetry={() => void addresses.refetch()} />
    </div>
  );
}

/** The way from the street to the door, wherever an address is typed. `id` keeps two forms on one page apart. */
export function DoorFields({ id, value, onChange }: { id: string; value: Door; onChange: (door: Door) => void }) {
  return (
    <>
      <Field label="Estate (optional)" htmlFor={`${id}-estate`}>
        <Input id={`${id}-estate`} value={value.estate} maxLength={80} placeholder="Friends Colony Estate" autoComplete="off"
          onChange={(e) => onChange({ ...value, estate: e.target.value })} />
      </Field>
      <Field label="House, block, floor or flat (optional)" htmlFor={`${id}-building`}>
        <Input id={`${id}-building`} value={value.building} maxLength={80} placeholder="Block C, flat 4" autoComplete="off"
          onChange={(e) => onChange({ ...value, building: e.target.value })} />
      </Field>
      <Field label="Gate or entrance (optional)" htmlFor={`${id}-gate`}>
        <Input id={`${id}-gate`} value={value.gate} maxLength={120} placeholder="Second gate, by the pharmacy" autoComplete="off"
          onChange={(e) => onChange({ ...value, gate: e.target.value })} />
      </Field>
    </>
  );
}
