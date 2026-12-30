"use client";

import { ApiError, type OperationsConfig, type OperationsLimits } from "@gudmeal/api-client";
import { Button, Card, ErrorState, Field, Input, Skeleton, Toggle } from "@gudmeal/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { useApi } from "@/lib/api";
import { SAYS_SO } from "@/lib/asking";
import { useCan } from "@/lib/can";
import { useStep } from "@/lib/step";

type Part = keyof OperationsLimits;
/** A number between the limits of the API's domain/operations.py, which refuses any other without saying which one it was. */
interface Limit {
  /** Its place in the part: "reopen_days", or "solve_hours.urgent" for one of several. */
  key: string; label: string; unit?: "minutes" | "hours" | "days" | "%"; min: number; max: number; hint?: string;
  /** Kept in seconds, written in minutes. */
  seconds?: true;
  /** Can be left empty: then the server's own value counts. */
  own?: true;
}
interface Switch { key: string; on: string }
type Values = Record<string, unknown>;
interface Group {
  part: Part; title: string; about?: string; limits: Limit[]; switches: Switch[];
  /** What is wrong between its fields, though each of them is allowed. */
  clash?: (values: Values) => string | null;
}

/** A value at its place ("solve_hours.urgent"); undefined when the server does not have it. */
const valueAt = (values: Values, key: string) => key.split(".").reduce<unknown>((at, name) => (at as Values | undefined)?.[name], values);

/** The values with another one at this place. What stands next to it goes back too: the server gives what is left out its
 * own value again. */
function put(values: Values, key: string, value: unknown): Values {
  const [name = "", ...inside] = key.split(".");
  return { ...values, [name]: inside.length ? put((values[name] ?? {}) as Values, inside.join("."), value) : value };
}

/** From the most urgent on, as the Support page calls them. */
const URGENCY = [["urgent", "an urgent request"], ["high", "a request of high priority"], ["normal", "a normal request"], ["low", "a request of low priority"]] as const;
const forEachUrgency = (key: string, does: string, unit: Limit["unit"]) =>
  URGENCY.map(([level, request]): Limit => ({ key: `${key}.${level}`, label: `${does} ${request} within`, unit, min: 1, max: 20_160 }));
function urgentFirst(values: Values, key: string): boolean {
  const times = URGENCY.map(([level]) => valueAt(values, `${key}.${level}`)).filter((time) => typeof time === "number");
  return times.every((time, i) => i === 0 || time >= times[i - 1]!);
}
const weight = (key: string, what: string): Limit => ({ key: `weights.${key}`, label: `Weight: ${what}`, min: 0, max: 100 });

const GROUPS: Group[] = [
  {
    part: "shops", title: "Shops", switches: [], limits: [
      { key: "accept_seconds", label: "Time to answer a new order", unit: "minutes", min: 1, max: 60, seconds: true, own: true },
      { key: "accept_alert_percent", label: "Tell the team when this much of that time is over", unit: "%", min: 10, max: 100 },
      { key: "prep_late_minutes", label: "Tell the team when an order is not ready this long after its time", unit: "minutes", min: 0, max: 120 },
      { key: "more_time_max_minutes", label: "Most time a shop can add to one order", unit: "minutes", min: 0, max: 180 },
      { key: "rejections_per_day", label: "Tell the team when a shop loses this many orders in a day", min: 1, max: 100, hint: "Refused, or not answered in time." },
      { key: "late_orders_per_week", label: "Tell the team when a shop is late with this many orders in a week", min: 1, max: 100 },
    ],
  },
  {
    part: "riders", title: "Riders", limits: [
      { key: "call_lead_minutes", label: "Call a rider this long before the order is ready", unit: "minutes", min: 0, max: 999, own: true, hint: "999: as soon as the shop accepts." },
      { key: "no_rider_minutes", label: "Tell the team when no rider was found for", unit: "minutes", min: 1, max: 120 },
      { key: "to_shop_minutes", label: "Time to get to the shop", unit: "minutes", min: 5, max: 180, hint: "After that we ask the rider, and tell the team." },
      { key: "release_after_minutes", label: "If they still do not come, call another rider after", unit: "minutes", min: 1, max: 120 },
      { key: "silent_minutes", label: "Tell the team when a rider's phone sends no position for", unit: "minutes", min: 3, max: 120 },
      { key: "dropped_jobs_per_week", label: "Tell the team when a rider gives back this many jobs in a week", min: 1, max: 100 },
    ], switches: [
      { key: "release_automatically", on: "Call another rider without asking the team when the first one does not come" },
      { key: "pickup_needs_ready", on: "Riders can collect an order only after the shop pressed Ready" },
      { key: "pickup_code", on: "Riders need the code from the shop's order card to collect an order" },
    ],
  },
  {
    part: "delivery", title: "Delivery", switches: [], limits: [
      { key: "late_minutes", label: "Tell the team when an order is later than promised by", unit: "minutes", min: 0, max: 240 },
      { key: "tell_customer_minutes", label: "Tell the customer when it takes longer by", unit: "minutes", min: 3, max: 120 },
      { key: "almost_there_minutes", label: "Tell the customer when the rider is this close", unit: "minutes", min: 1, max: 30 },
      { key: "no_rider_choice_minutes", label: "Customers may cancel when no rider was found for", unit: "minutes", min: 5, max: 240, hint: "They get everything back." },
      { key: "not_collected_minutes", label: "Tell the team when an order to collect is not collected within", unit: "minutes", min: 10, max: 1440, hint: "The customer is reminded too." },
    ],
  },
  {
    part: "cancellations", title: "Cancelling", switches: [], limits: [
      { key: "free_minutes_after_accept", label: "Customers may cancel this long after the shop accepted", unit: "minutes", min: 0, max: 60, hint: "0: only until the shop accepts." },
      { key: "dispute_hours", label: "How long customers can say that an order never arrived", unit: "hours", min: 48, max: 720, hint: "Our refund policy promises 48 hours." },
    ],
  },
  {
    part: "changes", title: "Something is sold out", switches: [], limits: [
      { key: "answer_minutes", label: "Time for the customer to choose what we do", unit: "minutes", min: 2, max: 60, hint: "After that it comes off the order, and they get the money for it back." },
    ],
  },
  {
    part: "support", title: "Support",
    about: "Whoever asks us reads how soon we aim to answer. A request that waits longer is overdue: it is passed on and gets more urgent.",
    switches: [], limits: [
      ...forEachUrgency("first_answer_minutes", "Answer", "minutes"),
      ...forEachUrgency("solve_hours", "Solve", "hours"),
      { key: "reopen_days", label: "How long people can open a solved request again", unit: "days", min: 1, max: 60 },
    ],
    clash: (values) => (!urgentFirst(values, "first_answer_minutes") ? "What is more urgent can't have more time for our answer."
      : !urgentFirst(values, "solve_hours") ? "What is more urgent can't have more time to be solved." : null),
  },
  {
    part: "reliability", title: "How shops are doing",
    about: "Every shop gets a score from 0 to 100, from its own orders. The weights say how much each part counts: only how they compare with each other matters, and a part with 0 does not count.",
    limits: [
      { key: "days", label: "Count the orders of the last", unit: "days", min: 7, max: 90 },
      { key: "min_orders", label: "Orders a shop needs before it has a score", min: 1, max: 500 },
      { key: "late_tolerance_minutes", label: "How much later than the shop said is still in time", unit: "minutes", min: 0, max: 60 },
      weight("accepting", "it takes the orders it gets"),
      weight("keeping", "it does not call them off later"),
      weight("on_time", "it is ready in time"),
      weight("correct", "nothing is missing or wrong"),
      weight("rating", "the stars from customers"),
      { key: "low_score", label: "A score below this is low", min: 0, max: 100, hint: "A low score never hides or stops a shop." },
    ],
    switches: [{ key: "affects_listing", on: "Shops with a low score come after others that are as near" }],
    clash: ({ weights }) => {
      const all = Object.values((weights ?? {}) as Values);
      return all.length > 0 && all.every((each) => each === 0) ? "At least one weight has to be more than 0." : null;
    },
  },
];

const valuesOf = (limits: OperationsLimits | undefined, part: Part) => (limits?.[part] ?? {}) as Values;
const written = (limit: Limit, value: unknown) => (typeof value === "number" ? String(limit.seconds ? value / 60 : value) : "");

/** What to keep for what was typed: null for the server's own value, undefined when it can't be saved. */
function toKeep(limit: Limit, typed: string): number | null | undefined {
  if (!typed.trim()) return limit.own ? null : undefined;
  const value = Number(typed);
  const kept = limit.seconds ? value * 60 : value;
  return value >= limit.min && value <= limit.max && Number.isInteger(kept) ? kept : undefined;
}

/** A setting of this card by its place in the document ("riders.no_rider_minutes"), for the audit log: what it is called here, and
 * how a value of it is written. */
export function settingAt(field: string): { name: string; says: (value: unknown) => string } | undefined {
  const [part, ...inside] = field.split(".");
  const group = GROUPS.find((each) => each.part === part);
  const key = inside.join(".");
  const limit = group?.limits.find((each) => each.key === key);
  if (limit) return { name: `${group!.title}: ${limit.label}${limit.unit ? ` (${limit.unit})` : ""}`, says: (value) => written(limit, value) };
  const turned = group?.switches.find((each) => each.key === key);
  return turned && { name: `${group!.title}: ${turned.on}`, says: (value) => (value ? "yes" : "no") };
}

type Typed = Partial<Record<Part, Record<string, string | boolean>>>;

/** A part of the settings with what was typed for it here, and whether that can be saved. */
function withTyped({ part, limits, clash }: Group, config: OperationsLimits, typed: Typed) {
  const news = Object.entries(typed[part] ?? {}).map(([key, now]) => {
    const limit = limits.find((each) => each.key === key);
    return [key, limit && typeof now === "string" ? toKeep(limit, now) : now] as const;
  });
  const values = news.reduce((all, [key, value]) => put(all, key, value), valuesOf(config, part));
  const wrong = news.length ? clash?.(values) ?? null : null; // what is saved already fits
  return { part, values, wrong, changed: news.length > 0, fits: !wrong && news.every(([, value]) => value !== undefined) };
}

/** How long shops, riders and we ourselves may take, who hears when it takes longer, and how a shop's score is made
 * (`/v1/admin/config/operations`, ADR-0040, 0042, 0043 and 0046). */
export function OperationsCard() {
  const api = useApi();
  const can = useCan();
  const qc = useQueryClient();
  const id = useId();
  const stored = useQuery({ queryKey: ["operations-config"], queryFn: () => api.admin.operationsConfig(), ...SAYS_SO });
  /** What was changed here, as typed, and in which version: a newer one must not mix with it. */
  const [draft, setDraft] = useState<{ base: OperationsConfig; typed: Typed } | null>(null);
  const [savedAs, setSavedAs] = useState<number | null>(null);
  const save = useStep((config: OperationsConfig) => api.admin.saveOperationsConfig(config), (answer) => {
    qc.setQueryData(["operations-config"], answer);
    setSavedAs(answer.version);
    setDraft(null);
  });
  if (stored.isLoading) return <Skeleton className="h-96" />;
  const config = draft?.base ?? stored.data;
  if (!config) return <ErrorState message={stored.error?.message ?? "Unavailable"} onRetry={() => stored.refetch()} />;

  const mayChange = can("config:write");
  const typed = draft?.typed ?? {};
  const type = (part: Part, key: string, value: string | boolean) => {
    save.clear();
    setSavedAs(null);
    setDraft({ base: config, typed: { ...typed, [part]: { ...typed[part], [key]: value } } });
  };
  // Only what was changed is written: the rest goes back as it came, also what this page does not know.
  const changes = GROUPS.map((group) => withTyped(group, config, typed));
  const publish = () => save.run({ ...config, ...Object.fromEntries(changes.filter((c) => c.changed).map((c) => [c.part, c.values])) });
  const conflict = save.error instanceof ApiError && save.error.code === "version_conflict";
  const loadAgain = () => { save.clear(); setDraft(null); void stored.refetch(); };

  return (
    <Card className="space-y-6 p-5">
      <div>
        <h2 className="font-semibold">Order watch, shops and riders</h2>
        <p className="text-sm text-muted">
          How long shops, riders and our own team may take, who hears when it takes longer, and what a shop&apos;s score is made of. Version {config.version}.
          {mayChange ? " A change counts within half a minute and is written to the audit log." : " Only an administrator can change it."}
        </p>
      </div>
      {GROUPS.map(({ part, title, about, ...group }, i) => {
        const values = valuesOf(config, part);
        const defaults = valuesOf(config.defaults, part);
        const known = ({ key }: { key: string }) => valueAt(values, key) !== undefined; // an older server does not have them all
        const [limits, switches, clash] = [group.limits.filter(known), group.switches.filter(known), changes[i]!.wrong];
        if (!limits.length && !switches.length) return null;
        return (
          <fieldset key={part} disabled={!mayChange || save.busy} className="space-y-4">
            <legend className="mb-2 text-sm font-bold">{title}</legend>
            {about && <p className="text-sm text-muted">{about}</p>}
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {limits.map((limit) => (
                <LimitField key={limit.key} id={`${id}-${part}-${limit.key}`} limit={limit} value={valueAt(values, limit.key)} counts={valueAt(defaults, limit.key)}
                  typed={typed[part]?.[limit.key] as string | undefined} onType={(text) => type(part, limit.key, text)} />
              ))}
            </div>
            {clash && <p role="alert" className="text-sm font-medium text-danger">{clash}</p>}
            {switches.length > 0 && (
              <div className="flex flex-col items-start gap-3">
                {switches.map(({ key, on }) => (
                  <Toggle key={key} className="min-h-11" label={on} disabled={!mayChange || save.busy}
                    checked={Boolean(typed[part]?.[key] ?? valueAt(values, key))} onChange={(value) => type(part, key, value)} />
                ))}
              </div>
            )}
          </fieldset>
        );
      })}
      {conflict ? (
        <div role="alert" className="space-y-2 rounded-md bg-accent-soft p-3 text-sm">
          <p className="font-semibold">{save.error?.message}</p>
          <p>What you changed here was not saved. Load the new settings and make your changes again.</p>
          <Button variant="outline" className="min-h-11" onClick={loadAgain}>Load them again</Button>
        </div>
      ) : save.error && <ErrorState message={save.error.message} />}
      {!draft && stored.error && <ErrorState message={stored.error.message} onRetry={() => stored.refetch()} />}
      {savedAs !== null && <p role="status" className="text-sm font-semibold">Saved as version {savedAs}.</p>}
      {mayChange && <Button className="min-h-11" loading={save.busy} disabled={!draft || conflict || !changes.every((c) => c.fits)} onClick={publish}>Save these settings</Button>}
    </Card>
  );
}

/** `value`: as saved. `counts`: the value that counts now, which is the server's own one while none is saved. */
function LimitField({ id, limit, value, counts, typed, onType }: {
  id: string; limit: Limit; value: unknown; counts: unknown; typed: string | undefined; onType: (text: string) => void;
}) {
  const now = typed ?? written(limit, value);
  const own = value == null ? written(limit, counts) : "";
  const hints = [limit.hint];
  if (limit.own) {
    hints.unshift(now.trim() ? "Leave it empty to use the server's own value." : `Empty: the server's own value counts${own && `, now ${own} ${limit.unit}`}.`);
  }
  const wrong = typed !== undefined && toKeep(limit, typed) === undefined;
  return (
    <Field label={limit.unit ? `${limit.label} (${limit.unit})` : limit.label} htmlFor={id} hint={hints.filter(Boolean).join(" ") || undefined}
      error={wrong ? `Enter a ${limit.seconds ? "" : "whole "}number from ${limit.min} to ${limit.max}${limit.own ? ", or nothing" : ""}.` : undefined}>
      <Input id={id} type="number" inputMode="decimal" min={limit.min} max={limit.max} step={limit.seconds ? "any" : 1} placeholder={limit.own && own}
        aria-invalid={wrong || undefined} value={now} onChange={(e) => onType(e.target.value)} />
    </Field>
  );
}
