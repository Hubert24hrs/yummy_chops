"use client";

import { formatWhen, type StaffRole, type TeamMember } from "@gudmeal/api-client";
import { Badge, Button, Card, EmptyState, ErrorState, Field, Input, Skeleton } from "@gudmeal/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Dialog, DialogButtons, LONG_LABEL, Refused } from "@/components/dialog";
import { TryingAgain } from "@/components/trying-again";
import { useApi } from "@/lib/api";
import { READ_ONCE } from "@/lib/asking";
import { useMe } from "@/lib/can";
import { STAFF_ROLES, isStaffRole, roleNames } from "@/lib/roles";
import { useStep } from "@/lib/step";

const ROLES = Object.keys(STAFF_ROLES).filter(isStaffRole);
/** Somebody can be a customer or a rider too: here only what they are on our team counts. */
const ourRoles = (person: TeamMember): StaffRole[] => ROLES.filter((role) => person.roles.includes(role));
const nameOf = (person: TeamMember): string => person.name ?? person.email ?? "Somebody without a name";

export default function TeamPage() {
  const api = useApi();
  const qc = useQueryClient();
  const me = useMe();
  const team = useQuery({ queryKey: ["team"], queryFn: () => api.admin.team(), ...READ_ONCE });
  const [email, setEmail] = useState("");
  const [about, setAbout] = useState<TeamMember | null>(null); // whose roles are open
  const [now, setNow] = useState<string | null>(null); // what was just done here
  const open = (person: TeamMember) => { setNow(null); setAbout(person); };
  const find = useStep((address: string) => api.admin.findTeamMember(address), open);
  const saved = async (person: TeamMember) => {
    const roles = ourRoles(person);
    void qc.invalidateQueries({ queryKey: ["support-people"] });
    if (person.uid === me.data?.uid) void qc.invalidateQueries({ queryKey: ["me"] });
    await qc.invalidateQueries({ queryKey: ["team"] }); // the answer does not say when they were here
    setNow(roles.length ? `${nameOf(person)} is on our team now: ${roleNames(roles)}.` : `${nameOf(person)} is no longer on our team.`);
    setEmail("");
    setAbout(null);
  };

  return (
    <div tabIndex={-1} className="space-y-6 outline-none">
      <div>
        <h1 className="font-display text-3xl">Team</h1>
        <p className="text-sm text-muted">Who works with us in the Command Centre, and what each may do there. Somebody can have more than one role.</p>
      </div>
      <Card className="p-5">
        <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); if (email.trim()) find.run(email.trim()); }}>
          <h2 className="font-semibold">Add somebody</h2>
          <div className="max-w-md">
            <Field label="Their email address" htmlFor="team-email" error={find.error?.message} hint="They need an account at yummy247.com with this address.">
              <Input id="team-email" type="email" autoComplete="off" maxLength={120} required readOnly={find.busy} value={email} aria-invalid={!!find.error}
                onChange={(e) => { find.clear(); setEmail(e.target.value); }} />
            </Field>
          </div>
          <Button type="submit" className="min-h-11" loading={find.busy} disabled={!email.trim()}>Find their account</Button>
        </form>
      </Card>
      <p role="status" className="text-sm font-semibold">{now}</p>
      <section aria-label="On our team" className="space-y-3">
        {team.isError && team.data && <TryingAgain what="This list" />}
        {!team.data ? (
          team.isFetching ? <Skeleton className="h-64" /> : <ErrorState message={team.error?.message ?? "Unavailable"} onRetry={() => team.refetch()} />
        ) : team.data.length === 0 ? <EmptyState title="Nobody is on the list yet" /> : (
          <ul className="space-y-3">
            {team.data.map((person) => (
              <li key={person.uid} className="flex flex-wrap items-center gap-x-4 gap-y-3 rounded-md border border-border bg-surface p-4 text-sm">
                <div className="min-w-0 flex-1 basis-56 space-y-1 break-words">
                  <Who person={person} own={person.uid === me.data?.uid} />
                  <p>{roleNames(ourRoles(person))}</p>
                  <p className="text-xs text-muted">{person.seen_at ? `Last here: ${formatWhen(person.seen_at)}` : "Not here yet"}</p>
                </div>
                <Button variant="outline" className="min-h-11" aria-label={`Change roles of ${nameOf(person)}`} onClick={() => open(person)}>Change roles</Button>
              </li>
            ))}
          </ul>
        )}
      </section>
      {about && <RolesDialog person={about} onSaved={saved} onClose={() => setAbout(null)} />}
    </div>
  );
}

function Who({ person, own }: { person: TeamMember; own?: boolean }) {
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

/** What somebody may do. Whoever becomes an administrator, or is none any more, is a question of its own. */
function RolesDialog({ person, onSaved, onClose }: { person: TeamMember; onSaved: (person: TeamMember) => Promise<void>; onClose: () => void }) {
  const api = useApi();
  const had = ourRoles(person);
  const [wanted, setWanted] = useState(had);
  const [sure, setSure] = useState(false);
  const save = useStep(() => api.admin.setTeamRoles(person.uid, wanted), onSaved);
  const name = nameOf(person);
  const given = wanted.filter((role) => !had.includes(role));
  const taken = had.filter((role) => !wanted.includes(role));
  const admin = given.includes("super_admin") ? "given" : taken.includes("super_admin") ? "taken" : null;
  const tick = (role: StaffRole) => {
    save.clear();
    setSure(false);
    setWanted(ROLES.filter((each) => (each === role) !== wanted.includes(each)));
  };
  return (
    <Dialog title={`What may ${name} do?`} onClose={onClose} footer={
      <DialogButtons onClose={onClose}>
        <Button className={LONG_LABEL} loading={save.busy} disabled={!(given.length || taken.length) || (!!admin && !sure)} onClick={() => save.run()}>Save the roles</Button>
      </DialogButtons>
    }>
      <div className="space-y-4 text-sm">
        <div><Who person={person} /></div>
        <fieldset disabled={save.busy} className="min-w-0">
          <legend className="font-semibold">Roles</legend>
          {ROLES.map((role) => (
            <Tick key={role} checked={wanted.includes(role)} onChange={() => tick(role)}>
              <strong className="block">{STAFF_ROLES[role].label}</strong> <span className="text-muted">{STAFF_ROLES[role].may}</span>
            </Tick>
          ))}
        </fieldset>
        {admin && (
          <div role="alert" className="space-y-1 rounded-md bg-accent-soft p-3">
            <p className="font-semibold">{admin === "given" ? `Make ${name} an administrator?` : `Take the administrator role away from ${name}?`}</p>
            <p>{admin === "given"
              ? "They can then do everything here: change prices and settings, decide about money, and say who is on our team."
              : "They can't change prices, settings and our team any more."}</p>
            <Tick checked={sure} disabled={save.busy} onChange={() => setSure(!sure)}>{admin === "given" ? "Yes, they may do everything" : "Yes, take it away"}</Tick>
          </div>
        )}
        {had.length > 0 && wanted.length === 0 && <p>Without a role they are off our team, and off this list.</p>}
        {taken.length > 0 && <p>They are signed out everywhere, and have to sign in again.</p>}
        {given.length > 0 && taken.length === 0 && <p>If they are signed in now, the new role counts within an hour, or as soon as they sign in again.</p>}
        <Refused error={save.error} />
      </div>
    </Dialog>
  );
}

function Tick({ checked, disabled, onChange, children }: { checked: boolean; disabled?: boolean; onChange: () => void; children: React.ReactNode }) {
  return (
    <label className="flex min-h-11 cursor-pointer items-start gap-3 py-2.5">
      <input type="checkbox" className="mt-0.5 size-5 shrink-0 accent-primary" checked={checked} disabled={disabled} onChange={onChange} />
      <span className="min-w-0">{children}</span>
    </label>
  );
}
