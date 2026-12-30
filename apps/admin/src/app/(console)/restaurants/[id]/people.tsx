"use client";

import type { ShopPerson, ShopRole } from "@gudmeal/api-client";
import { Button, Card, EmptyState, ErrorState, Skeleton } from "@gudmeal/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Dialog, DialogButtons, LONG_LABEL, Refused } from "@/components/dialog";
import { FindPerson, Tick, Who, nameOf } from "@/components/person";
import { TryingAgain } from "@/components/trying-again";
import { useApi } from "@/lib/api";
import { READ_ONCE } from "@/lib/asking";
import { useStep } from "@/lib/step";

/** What somebody may do at a shop (`RESTAURANT_ABILITIES` in the API's security/rbac.py). */
const SHOP_ROLES: Record<ShopRole, { label: string; may: string }> = {
  owner: { label: "Owner", may: "May do everything there, also see the payouts and change the bank account that the shop's money goes to." },
  manager: { label: "Manager", may: "Looks after orders, the menu, prices, opening hours and other settings, and sees the figures. Not the payouts and the bank account." },
  staff: { label: "Staff", may: "Takes orders and gets them ready, opens and pauses the shop, and says what is sold out." },
};
const ROLES = Object.keys(SHOP_ROLES) as ShopRole[];

/** Who can open this shop on the shops' website. Only administrators give and take roles. */
export function ShopPeople({ id }: { id: string }) {
  const api = useApi();
  const qc = useQueryClient();
  const people = useQuery({ queryKey: ["shop-people", id], queryFn: () => api.admin.shopPeople(id), ...READ_ONCE });
  const [email, setEmail] = useState("");
  const [about, setAbout] = useState<ShopPerson | null>(null); // whose role is open
  const [now, setNow] = useState<string | null>(null); // what was just done here
  const open = (person: ShopPerson) => { setNow(null); setAbout(person); };
  const saved = async (person: ShopPerson) => {
    await qc.invalidateQueries({ queryKey: ["shop-people", id] });
    setNow(person.role ? `${nameOf(person)} works here now: ${SHOP_ROLES[person.role].label}.` : `${nameOf(person)} can't open this shop any more.`);
    setEmail("");
    setAbout(null);
  };
  return (
    <section aria-labelledby="works-here" tabIndex={-1} className="space-y-4 outline-none">
      <div>
        <h2 id="works-here" className="font-display text-2xl">Who works here</h2>
        <p className="text-sm text-muted">Everybody opens the shop with an account of their own, so that nobody needs the owner&apos;s password.</p>
      </div>
      <p role="status" className="text-sm font-semibold">{now}</p>
      {people.isError && people.data && <TryingAgain what="This list" />}
      {!people.data ? (
        people.isFetching ? <Skeleton className="h-32" /> : <ErrorState message={people.error?.message ?? "Unavailable"} onRetry={() => people.refetch()} />
      ) : people.data.length === 0 ? <EmptyState title="Nobody can open this shop" body="Its orders reach nobody. Add its owner." /> : (
        <ul className="space-y-3">
          {people.data.map((person) => (
            <li key={person.uid} className="flex flex-wrap items-center gap-x-4 gap-y-3 rounded-md border border-border bg-surface p-4 text-sm">
              <div className="min-w-0 flex-1 basis-56 space-y-1 break-words">
                <Who person={person} />
                <p>{person.role && SHOP_ROLES[person.role].label}</p>
              </div>
              <Button variant="outline" className="min-h-11" aria-label={`Change what ${nameOf(person)} may do`} onClick={() => open(person)}>Change</Button>
            </li>
          ))}
        </ul>
      )}
      {people.data && (
        <Card className="space-y-3 p-5">
          <h3 className="font-semibold">Add somebody</h3>
          <FindPerson id="shop-email" email={email} onEmail={setEmail}
            onFound={({ restaurant_roles: roles, ...person }) => open({ ...person, role: ROLES.find((role) => role === roles[id]) ?? null })} />
        </Card>
      )}
      {about && <RoleDialog shop={id} person={about} onSaved={saved} onClose={() => setAbout(null)}
        lastOwner={about.role === "owner" && !people.data?.some((p) => p.role === "owner" && p.uid !== about.uid)} />}
    </section>
  );
}

/** What somebody is here. Whoever becomes an owner reaches the shop's money, so that is a question of its own; and so is taking away
 * the last one. */
function RoleDialog({ shop, person, lastOwner, onSaved, onClose }: {
  shop: string; person: ShopPerson; lastOwner: boolean; onSaved: (person: ShopPerson) => Promise<void>; onClose: () => void;
}) {
  const api = useApi();
  const [wanted, setWanted] = useState<ShopRole | null | undefined>(person.role ?? undefined); // undefined: nothing is chosen yet
  const [sure, setSure] = useState(false);
  const save = useStep((role: ShopRole | null) => api.admin.setShopRole(shop, person.uid, role), onSaved);
  const name = nameOf(person);
  const changed = wanted !== undefined && wanted !== person.role;
  const question = !changed ? null
    : wanted === "owner" ? { ask: `Make ${name} an owner?`, does: "They can then change the bank account that the shop's money goes to. Ask the present owner first.", yes: "Yes, they are an owner" }
    : lastOwner ? { ask: "Leave the shop without an owner?", does: "Nobody there can then see the payouts or change the bank account.", yes: "Yes, it has no owner for now" }
    : null;
  const choose = (role: ShopRole | null) => { save.clear(); setSure(false); setWanted(role); };
  return (
    <Dialog title={`What may ${name} do here?`} onClose={onClose} footer={
      <DialogButtons onClose={onClose}>
        <Button className={LONG_LABEL} loading={save.busy} disabled={!changed || (!!question && !sure)} onClick={() => wanted !== undefined && save.run(wanted)}>Save</Button>
      </DialogButtons>
    }>
      <div className="space-y-4 text-sm">
        <div><Who person={person} /></div>
        <fieldset disabled={save.busy} className="min-w-0">
          <legend className="font-semibold">At this shop</legend>
          {ROLES.map((role) => (
            <Tick key={role} name="shop-role" checked={wanted === role} onChange={() => choose(role)}>
              <strong className="block">{SHOP_ROLES[role].label}</strong> <span className="text-muted">{SHOP_ROLES[role].may}</span>
            </Tick>
          ))}
          {person.role && (
            <Tick name="shop-role" checked={wanted === null} onChange={() => choose(null)}>
              <strong className="block">Doesn&apos;t work here any more</strong> <span className="text-muted">They can&apos;t open this shop. The rest of their account stays.</span>
            </Tick>
          )}
        </fieldset>
        {question && (
          <div role="alert" className="space-y-1 rounded-md bg-accent-soft p-3">
            <p className="font-semibold">{question.ask}</p>
            <p>{question.does}</p>
            <Tick checked={sure} disabled={save.busy} onChange={() => setSure(!sure)}>{question.yes}</Tick>
          </div>
        )}
        {changed && (
          <p>{person.role ? "They are signed out everywhere, and have to sign in again."
            : "They sign in to the shops' website with this account. If they are signed in now, the shop shows up within an hour, or as soon as they sign in again."}</p>
        )}
        <Refused error={save.error} />
      </div>
    </Dialog>
  );
}
