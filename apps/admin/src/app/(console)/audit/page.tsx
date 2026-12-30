"use client";

import { formatDayLabel, formatNaira, formatPeriod, formatTime, lagosDay, type AuditEvent, type PromoCode } from "@gudmeal/api-client";
import { Button, Card, DataTable, EmptyState, ErrorState, Field, Input, Select, Skeleton } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRef, useState } from "react";
import { TryingAgain } from "@/components/trying-again";
import { useApi } from "@/lib/api";
import { READ_ONCE, SAYS_SO } from "@/lib/asking";
import { useCan, useMe } from "@/lib/can";
import { BEARER } from "@/lib/refunds";
import { STAFF_ROLES, isStaffRole, roleNames } from "@/lib/roles";
import { settingAt } from "../config/operations-card";
import { inWords as gives } from "../growth/promo-codes";

/** The server gives the newest ones of the chosen days, and no more than this at once. */
const MOST = 500;
const AT_ONCE = 100; // rows, until somebody asks for more

/** What a record can be about (`resource_type` on the server), and where that is shown: the page and the permission it needs. */
const ABOUT: Record<string, { one: string; many: string; open?: [page: string, needs: string] }> = {
  order: { one: "Order", many: "Orders", open: ["/orders/", "orders:read_all"] },
  refund: { one: "Refund", many: "Refunds" },
  payment: { one: "Payment", many: "Payments" },
  customer: { one: "Customer", many: "Customers", open: ["/customers/", "users:read"] },
  support_ticket: { one: "Request", many: "Support requests", open: ["/support/", "support:manage"] },
  alert: { one: "Alert", many: "Alerts" },
  restaurant: { one: "Shop", many: "Shops", open: ["/restaurants/", "restaurants:manage"] },
  business: { one: "Business", many: "Businesses" },
  settlement: { one: "Payout to a shop", many: "Payouts to shops" },
  rider: { one: "Rider", many: "Riders", open: ["/riders/", "riders:manage"] },
  rider_kyc: { one: "Rider's ID card", many: "Riders' ID cards" },
  rider_payout: { one: "Payout to a rider", many: "Payouts to riders" },
  application: { one: "Application", many: "Applications" },
  hub: { one: "Hub", many: "Hubs" },
  carrier: { one: "Transport company", many: "Transport companies" },
  voucher: { one: "Promo code", many: "Promo codes" },
  user: { one: "Account", many: "Accounts and roles" },
  config: { one: "Settings", many: "Settings" },
  feature_flag: { one: "Switch", many: "Switches" },
};
/** What was done, where the server's own words for it say too little. Every other action reads well as it is. */
const DID: Record<string, string> = {
  "account.closure_requested": "asked to close it", "account.deleted": "account deleted", "config.operations_published": "times and rules changed",
  "config.pricing_updated": "prices changed", "config.waybill_network_updated": "hubs and routes changed", "flag.set": "turned on or off",
  "growth_config.saved": "points and invitations changed", "payout.paid": "paid", "payout.rejected": "turned down",
  "payout.returned": "the bank sent the money back", "refund.part_made": "a part of it was given back by hand, and the rest is sent",
  "restaurant.menu_imported": "menu changed with a spreadsheet",
  "settlement.returned": "the bank sent the money back", "settlements.generated": "statements made",
  "ticket.passed_on": "passed on", "ticket.reopened": "opened again", "ticket.shop_answered": "the shop answered", "ticket.updated": "answered or changed",
  "user.roles_set": "roles changed", "waybills.departed": "packages sent on", "whatsapp.linked": "WhatsApp connected", "whatsapp.unlinked": "WhatsApp disconnected",
};
/** Details whose name on the server says little to people. Those of a shop are called as on its own pages. */
const CALLED: Record<string, string> = {
  account_last4: "Account ending", auto_approved: "Approved by itself", avg_prep_minutes: "Average preparation time (minutes)", dietary: "Suitable for",
  id_type: "Kind of ID", is_accepting_orders: "Open for orders", liability: "Who bears it", max_select: "They can choose up to", min_order_kobo: "Minimum order",
  min_select: "They must choose", provider_refund_id: "Number at the payment provider", supports_delivery: "Delivery", supports_pickup: "Pickup",
  trip_reference: "Trip", unit_label: "Size or measure",
};
/** Names in the settings and of a promo code that say little to people, as the pages call them on which they are changed. */
const SETTING: Record<string, string> = {
  default_commission_bps: "commission from shops", service_fee_min_kobo: "lowest service fee", service_fee_max_kobo: "highest service fee", vat_bps: "VAT",
  small_order_threshold_kobo: "a small order is below", base_kobo: "start", base_by_size_kobo: "start", per_km_kobo: "each km by road", min_kobo: "lowest",
  max_kobo: "highest", parcel: "packages", rider_bonus_by_size_kobo: "extra for the rider", surge_bps: "busy-time factor", plus: "Yummy Chops Plus",
  free_delivery_min_subtotal_kobo: "free delivery on orders from", food: "items", auto: "without asking anybody", liability: "who bears it",
  pay_shop: "the shop still gets", pay_rider: "the rider still gets", redeem_min_subtotal_kobo: "voucher minimum order", referee_reward_kobo: "new customer's gift",
  referee_min_subtotal_kobo: "minimum order for the gift", referrer_reward_kobo: "reward for inviting", referrer_monthly_cap: "rewards per inviter per month",
  funded_by: "who pays for it", restaurant_id: "only at", usage_limit: "uses in total", per_customer_limit: "uses per customer", is_active: "active",
};
/** What the words for a promo code say already, and what is not about its rules. */
const OF_A_CODE = ["code", "kind", "value", "max_discount_kobo", "target", "min_subtotal_kobo", "description", "source", "customer_id", "used_count"];
const TYPED = ["reason", "note", "title"]; // by a person: shown as it is
const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]; // the server counts them from Monday
const FEW = 5; // new prices or settings, before the rest has to be opened
const LINK = "inline-flex min-h-11 items-center text-left font-semibold text-primary-strong";
const OPENS = "flex min-h-11 cursor-pointer items-center font-semibold text-primary-strong";
const EVERYTHING = { who: "", kind: "", id: "", from: "", to: "" };

const words = (key: string) => key.replaceAll("restaurant", "shop").replace(/[._]/g, " ").trim();
const upper = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);
/** The name of a detail. Amounts are written in naira, and rates in percent. */
const plain = (key: string) => words(key.replace(/_(kobo|bps)$/, ""));
const called = (key: string) => CALLED[key] ?? upper(plain(key));
const clock = (time: string) => formatTime(`2000-01-01T${time}:00+01:00`);
/** "25 Dec 2026, 1:00 PM": these records are kept for years. */
const when = (iso: string) => { const day = lagosDay(new Date(iso)); return `${formatDayLabel(day)} ${day.slice(0, 4)}, ${formatTime(iso)}`; };
/** The moment a day begins in Lagos, or some days after it. Nothing while no day is chosen, or while its year is still being typed. */
const startOf = (day: string, days = 0) => (/^2\d{3}-/.test(day) ? new Date(Date.parse(`${day}T00:00:00+01:00`) + days * 864e5).toISOString() : "");
/** Shops' statements are made for some days: their record has these instead of an id, and no first day when each shop's
 * statement began where its last one ended. */
function daysOf(id: string): string | undefined {
  const [, from, to] = /^(\d{4}-.+)?\.\.(\d{4}-.+)$/.exec(id) ?? [];
  return to && (from ? formatPeriod(from, to) : `Up to ${formatDayLabel(lagosDay(new Date(Date.parse(to) - 1)))}`); // it ends at midnight
}
/** Whose id it is, for those who may know it. */
type NameOf = (uid: string) => string | undefined;
const isRecord = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null && !Array.isArray(value);
const did = ({ action, resource_type }: AuditEvent) =>
  DID[action] ?? words(action.startsWith(`${resource_type}.`) ? action.slice(resource_type.length + 1) : action);

/** One detail in words; nothing when there is none. */
function inWords(key: string, value: unknown, nameOf: NameOf): string {
  if (value === null || value === undefined) return key.endsWith("_bps") ? "the same as for every shop" : "";
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (typeof value === "number") return key.endsWith("_kobo") ? formatNaira(value) : key.endsWith("_bps") ? `${value / 100}%` : String(value);
  if (Array.isArray(value)) return value.map((one) => inWords(key, one, nameOf)).join(value.some(isRecord) ? "; " : ", ");
  if (isRecord(value)) return ofShop(value) ?? Object.entries(value).map(([k, v]) => `${plain(k)} ${inWords(k, v, nameOf)}`).join(", ");
  const text = String(value);
  if (TYPED.includes(key)) return text;
  if (key === "liability" || key === "funded_by") return BEARER[text] ?? words(text);
  if (isStaffRole(text)) return STAFF_ROLES[text].label;
  if (/^\d{4}-\d\d-\d\dT/.test(text)) return when(text);
  return nameOf(text) ?? (/^[a-z]+(_[a-z]+)*$/.test(text) ? words(text) : text); // "customer_unavailable"
}

/** As people say it: when a shop is open, a choice of its menu, and a price that came with a spreadsheet. */
function ofShop(it: Record<string, unknown>): string | undefined {
  if (typeof it.open === "string" && typeof it.close === "string") return `${clock(it.open)} to ${clock(it.close)}`;
  if (typeof it.price_delta_kobo === "number") return `${it.name} ${formatNaira(it.price_delta_kobo)}${it.is_available === false ? " (sold out)" : ""}`;
  if (typeof it.price_before_kobo === "number" && typeof it.price_kobo === "number") return `${it.item} ${formatNaira(it.price_kobo)} (before: ${formatNaira(it.price_before_kobo)})`;
}

const byDay = ({ weekly, ...others }: Record<string, unknown>) =>
  (isRecord(weekly) ? { ...Object.fromEntries(DAYS.map((day, i) => [day, weekly[i]])), ...others } : others);

/** What somebody changed: as it is now, and as it was before unless it is new. Of the opening hours only the days that are different. */
function changes(now: Record<string, unknown>, before: Record<string, unknown> | undefined, nameOf: NameOf, of = ""): [what: string, text: string][] {
  return Object.keys(now).flatMap((key): [string, string][] => {
    const [is, was] = [now[key], before?.[key]];
    if (JSON.stringify(is) === JSON.stringify(was)) return [];
    if (isRecord(is) && isRecord(was)) return changes(byDay(is), byDay(was), nameOf, `${of}${called(key)}, `);
    const say = (value: unknown) => inWords(key, value, nameOf) || (DAYS.includes(key) ? "closed" : "nothing");
    return [[of + called(key), before ? `${say(is)} (before: ${say(was)})` : say(is)]];
  });
}

type Line = [what: string, text: string];
/** What is different in a document of settings, by the place of each one in it (`what_changed` on the server). */
interface Different { field: string; before: unknown; after: unknown }

/** "refunds.rules.late_delivery.fees" is "Refunds, late delivery, fees". */
const settingName = (field: string) =>
  upper(field.split(".").filter((part) => part !== "rules").map((part) => SETTING[part] ?? plain(part).replaceAll("-", " ")).join(", "));

function settingValue(field: string, value: unknown, nameOf: NameOf): string {
  if (typeof value !== "number") return inWords(field.split(".").at(-1)!, value ?? "", nameOf) || "nothing";
  if (field.endsWith("surge_bps")) return String(value / 10_000);
  if (field.startsWith("refunds.")) return `${value}%`;
  return inWords(/[^.]+_(kobo|bps)(?=\.|$)/.exec(field)?.[0] ?? field, value, nameOf); // "parcel.base_by_size_kobo.small" is money too
}

const different = (list: Different[], nameOf: NameOf): Line[] => list.map(({ field, before, after }) => {
  const known = settingAt(field);
  const say = (value: unknown) => (known ? known.says(value) || "nothing" : settingValue(field, value, nameOf));
  return [known?.name ?? settingName(field), `${say(before)} → ${say(after)}`];
});

/** What a promo code gives, in the words of its own page, and then what else was set or is different. */
function promoCode(code: Record<string, unknown>, list: Different[] | undefined, nameOf: NameOf): Line[] {
  const now = gives(code as unknown as PromoCode);
  const was = gives({ ...code, ...Object.fromEntries((list ?? []).map(({ field, before }) => [field, before])) } as unknown as PromoCode);
  const others = list ? different(list.filter(({ field }) => !OF_A_CODE.includes(field)), nameOf)
    : Object.entries(code).filter(([key, value]) => value !== null && !OF_A_CODE.includes(key))
      .map(([key, value]): Line => [settingName(key), settingValue(key, value, nameOf)]);
  return [["Gives", was === now ? now : `${was} → ${now}`], ...others];
}

/** Who did what, when and why: everything that may matter later. The database refuses to change or delete a record. */
export default function AuditPage() {
  const api = useApi();
  const can = useCan();
  const me = useMe().data;
  const [want, setWant] = useState(EVERYTHING);
  const [typed, setTyped] = useState(""); // an id, until "Find" is pressed
  const [shown, setShown] = useState(AT_ONCE);
  const top = useRef<HTMLParagraphElement>(null);
  const [since, until] = [startOf(want.from), startOf(want.to, 1)];
  const turned = !!since && !!until && since >= until;
  const list = useQuery({
    queryKey: ["audit", want.who, want.kind, want.id, since, until],
    queryFn: () => api.admin.audit({ actor_id: want.who, resource_type: want.kind, resource_id: want.id, since, until, limit: MOST }),
    enabled: !turned, ...READ_ONCE,
  });
  // Names are only for those who may know them. The others see the id and the role.
  const seesTeam = can("users:manage_roles");
  const team = useQuery({ queryKey: ["team"], queryFn: () => api.admin.team(), enabled: seesTeam, ...SAYS_SO });
  const desk = useQuery({ queryKey: ["support-people"], queryFn: () => api.admin.supportPeople(), enabled: !seesTeam && can("support:manage"), ...SAYS_SO });
  const names = new Map([
    ...(desk.data ?? []).map((p) => [p.uid, p.name] as const), ...(team.data ?? []).map((p) => [p.uid, p.name ?? p.email ?? p.uid] as const),
    ["system", "The platform itself"] as const, ...(me ? [[me.uid, "You"] as const] : []),
  ]);
  const nameOf = (uid: string) => names.get(uid);

  const choose = (change: Partial<typeof EVERYTHING>) => {
    setWant({ ...want, ...change });
    if (change.id !== undefined) setTyped(change.id);
    setShown(AT_ONCE);
  };
  /** From a row: the list becomes another one, so its beginning is the place to be. */
  const jump = (change: Partial<typeof EVERYTHING>) => { choose(change); top.current?.focus(); };

  const rows = list.data ?? [];
  const days = !!since || !!until;
  const more = rows.length >= MOST // then there are older ones that did not come with it
    ? ` Only the newest ${MOST}${days ? " of these days" : ""} can be shown at once. They go back to ${when(rows[rows.length - 1]!.occurred_at)}. To see older ones, choose ${days ? "fewer" : "the"} days, a person or what it was about.` : "";

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-display text-3xl">Audit log</h1>
        <p className="text-sm text-muted">Who did what, when and why. Nobody can change or delete a record, not even an administrator.</p>
      </div>
      <Card className="space-y-4 p-5">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Field label="Who did it" htmlFor="audit-who">
            <Select id="audit-who" value={want.who} onChange={(e) => choose({ who: e.target.value })}>
              <option value="">Everybody</option>
              {me && <option value={me.uid}>You</option>}
              {[...names].filter(([uid]) => uid !== me?.uid).map(([uid, name]) => <option key={uid} value={uid}>{name}</option>)}
              {want.who && !nameOf(want.who) && <option value={want.who}>{want.who}</option>}
            </Select>
          </Field>
          <Field label="What it was about" htmlFor="audit-kind">
            <Select id="audit-kind" value={want.kind} onChange={(e) => choose({ kind: e.target.value, id: "" })}>
              <option value="">Everything</option>
              {Object.entries(ABOUT).map(([kind, { many }]) => <option key={kind} value={kind}>{many}</option>)}
              {want.kind && !ABOUT[want.kind] && <option value={want.kind}>{upper(words(want.kind))}</option>}
            </Select>
          </Field>
          <Field label="From" htmlFor="audit-from"><Input id="audit-from" type="date" max={lagosDay()} value={want.from} onChange={(e) => choose({ from: e.target.value })} /></Field>
          <Field label="To" htmlFor="audit-to" error={turned ? "This day comes before the first one" : undefined}>
            <Input id="audit-to" type="date" max={lagosDay()} aria-invalid={turned || undefined} value={want.to} onChange={(e) => choose({ to: e.target.value })} />
          </Field>
        </div>
        <form className="space-y-1.5" onSubmit={(e) => { e.preventDefault(); choose({ id: typed.trim() }); }}>
          <label htmlFor="audit-id" className="text-sm font-semibold">Only one order, person or shop</label>
          <div className="flex flex-wrap gap-2">
            <div className="w-72 max-w-full"><Input id="audit-id" autoComplete="off" maxLength={128} aria-describedby="audit-id-hint" value={typed} onChange={(e) => setTyped(e.target.value)} /></div>
            <Button type="submit" variant="outline" className="min-h-11" disabled={typed.trim() === want.id}>Find</Button>
            {Object.values(want).some(Boolean) && <Button variant="ghost" className="min-h-11" onClick={() => choose(EVERYTHING)}>Show everything</Button>}
          </div>
          <p id="audit-id-hint" className="text-xs text-muted">Its id: the last part of the address of its page.</p>
        </form>
      </Card>

      {list.isError && list.data && <TryingAgain what="This list" />}
      <p ref={top} tabIndex={-1} role="status" className="text-sm text-muted outline-none">
        {rows.length > 0 && `${rows.length === 1 ? "1 record" : `${rows.length} records`}.${more}`}
      </p>
      {turned ? null : !list.data ? (
        list.isFetching ? <Skeleton className="h-96" /> : <ErrorState message={list.error?.message ?? "Unavailable"} onRetry={() => list.refetch()} />
      ) : rows.length === 0 ? (
        <EmptyState title={Object.values(want).some(Boolean) ? "No record like this" : "Nothing on record yet"} />
      ) : (
        <>
          <DataTable rows={rows.slice(0, shown)} rowKey={(e) => e.id} columns={[
            { key: "t", header: "When", className: "whitespace-nowrap", render: (e) => when(e.occurred_at) },
            { key: "a", header: "What", render: (e) => {
              const about = ABOUT[e.resource_type];
              const kind = about?.one ?? upper(words(e.resource_type));
              const code = e.resource_type === "order" && e.details?.code;
              const name = code ? String(code) : nameOf(e.resource_id) ?? daysOf(e.resource_id) ?? e.resource_id;
              return (
                <div className="min-w-44">
                  <p className="font-semibold">{kind}: {did(e)}</p>
                  {about?.open && can(about.open[1])
                    ? <Link href={about.open[0] + encodeURIComponent(e.resource_id)} className={`${LINK} break-all`}>{name}</Link> : <p className="break-all">{name}</p>}
                  {want.id !== e.resource_id && (
                    <button type="button" className={LINK} aria-label={`Everything about this: ${kind} ${name}`}
                      onClick={() => jump({ ...EVERYTHING, kind: e.resource_type, id: e.resource_id })}>Everything about this</button>
                  )}
                </div>
              );
            } },
            { key: "who", header: "Who", render: (e) => {
              const name = nameOf(e.actor_id);
              const roles = roleNames(e.actor_roles) || upper(e.actor_roles.map(words).join(", "));
              return (
                <div className="min-w-36">
                  <p className={name ? "font-semibold" : "break-all"}>{name ?? e.actor_id}</p>
                  {e.actor_id !== "system" && roles && <p className="text-xs text-muted">{roles}</p>}
                  {want.who !== e.actor_id && e.actor_id !== "system" && (
                    <button type="button" className={LINK} aria-label={`Only this person: ${name ?? e.actor_id}`} onClick={() => jump({ who: e.actor_id })}>Only this person</button>
                  )}
                </div>
              );
            } },
            { key: "d", header: "Details", render: (e) => <Details event={e} nameOf={nameOf} /> },
          ]} />
          {rows.length > shown && <Button variant="outline" className="min-h-11" onClick={() => setShown(shown + AT_ONCE)}>Show {Math.min(AT_ONCE, rows.length - shown)} more</Button>}
        </>
      )}
    </div>
  );
}

/** Why, and with what. Whole settings and the prices of a spreadsheet are long: they open when somebody wants to read them. */
function Details({ event, nameOf }: { event: AuditEvent; nameOf: NameOf }) {
  const { changes: listed, ...details } = event.details ?? {};
  const { now, before, prices, prices_changed } = details;
  const changed = isRecord(now) ? changes(now, isRecord(before) ? before : undefined, nameOf) : [];
  const sheet: unknown[] = Array.isArray(prices) && prices.length > FEW ? prices : [];
  const list = Array.isArray(listed) ? (listed as Different[]) : undefined; // an older record does not say what changed
  const code = event.resource_type === "voucher" && typeof details.value === "number";
  const settings: Line[] = code ? promoCode(details, list, nameOf) : list?.length === 0 ? [["Changes", "none"]] : different(list ?? [], nameOf);
  const whole = code || (!!list && event.action === "growth_config.saved"); // the record is the document itself
  const said = [ // in another place or in other words
    ...(event.resource_type === "order" ? ["code"] : []), ...(sheet.length > 0 ? ["prices"] : []),
    ...(changed.length > 0 ? ["now", "before", "changed", "price_kobo", "price_before_kobo"] : []),
  ];
  const all = Object.entries(details).filter(([key]) => !said.includes(key));
  const long = whole ? all : all.filter(([, value]) => isRecord(value) && Object.keys(value).length > 0);
  const lines = (whole ? [] : all).filter(([, value]) => !isRecord(value))
    .map(([key, value]) => [key, inWords(key, value, nameOf)] as const).filter(([, text]) => text)
    .sort(([a], [b]) => Number(b === "reason") - Number(a === "reason")); // the database keeps them in an order of its own
  return (
    <div className="min-w-64 max-w-xl space-y-1">
      <Lines lines={[...lines.map(([key, text]): Line => [called(key), text]), ...changed, ...settings.slice(0, FEW)]} />
      {settings.length > FEW && (
        <details>
          <summary className={OPENS}>Show {settings.length - FEW} more</summary>
          <Lines lines={settings.slice(FEW)} />
        </details>
      )}
      {sheet.length > 0 && (
        <details>
          <summary className={OPENS}>Show the new prices</summary>
          {Number(prices_changed) > sheet.length && <p>Only the first {sheet.length} of {String(prices_changed)} are on record.</p>}
          <ul className="space-y-1 break-words text-xs">{sheet.map((price, i) => <li key={i}>{inWords("prices", price, nameOf)}</li>)}</ul>
        </details>
      )}
      {long.length > 0 && (
        <details>
          <summary className={OPENS}>Show all of it</summary>
          <pre className="whitespace-pre-wrap break-words text-xs">{JSON.stringify(Object.fromEntries(long), null, 2)}</pre>
        </details>
      )}
    </div>
  );
}

const Lines = ({ lines }: { lines: Line[] }) => (
  <dl className="space-y-1">
    {lines.map(([what, text], i) => (
      <div key={i}>
        <dt className="inline text-muted">{what}: </dt>
        <dd className="inline whitespace-pre-wrap break-words">{text}</dd>
      </div>
    ))}
  </dl>
);
