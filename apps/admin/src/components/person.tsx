"use client";

import type { TeamMember } from "@gudmeal/api-client";
import { Badge, Button, Field, Input } from "@gudmeal/ui";
import type { ReactNode } from "react";
import { useApi } from "@/lib/api";
import { useStep } from "@/lib/step";

type Person = Pick<TeamMember, "name" | "email" | "email_verified" | "disabled">;

export const nameOf = (person: Pick<Person, "name" | "email">): string => person.name ?? person.email ?? "Somebody without a name";

/** Somebody's name and address, and what is wrong with the account. */
export function Who({ person, own }: { person: Person; own?: boolean }) {
  return (
    <>
      <p className="flex flex-wrap items-center gap-2">
        <strong className="min-w-0 break-words">{nameOf(person)}</strong>
        {own && <Badge tone="info">You</Badge>}
        {person.disabled && <Badge tone="danger">Account switched off</Badge>}
        {person.email && !person.email_verified && <Badge tone="warning">Address not confirmed</Badge>}
      </p>
      {person.name && person.email && <p className="break-all text-muted">{person.email}</p>}
    </>
  );
}

/** Looks up the account of somebody who is to get a role. Whoever uses it keeps the address, and empties it once that is done. */
export function FindPerson({ id, email, onEmail, onFound }: { id: string; email: string; onEmail: (email: string) => void; onFound: (person: TeamMember) => void }) {
  const api = useApi();
  const find = useStep((address: string) => api.admin.findTeamMember(address), onFound);
  return (
    <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); if (email.trim()) find.run(email.trim()); }}>
      <div className="max-w-md">
        <Field label="Their email address" htmlFor={id} error={find.error?.message} hint="They need an account at yummy247.com with this address.">
          <Input id={id} type="email" autoComplete="off" maxLength={120} required readOnly={find.busy} value={email} aria-invalid={!!find.error}
            onChange={(e) => { find.clear(); onEmail(e.target.value); }} />
        </Field>
      </div>
      <Button type="submit" className="min-h-11" loading={find.busy} disabled={!email.trim()}>Find their account</Button>
    </form>
  );
}

/** One answer of a list, large enough for a finger: a box to tick, or with `name` one of several to choose from. */
export function Tick({ checked, disabled, name, onChange, children }: { checked: boolean; disabled?: boolean; name?: string; onChange: () => void; children: ReactNode }) {
  return (
    <label className="flex min-h-11 cursor-pointer items-start gap-3 py-2.5">
      <input type={name ? "radio" : "checkbox"} name={name} className="mt-0.5 size-5 shrink-0 accent-primary" checked={checked} disabled={disabled} onChange={onChange} />
      <span className="min-w-0">{children}</span>
    </label>
  );
}
