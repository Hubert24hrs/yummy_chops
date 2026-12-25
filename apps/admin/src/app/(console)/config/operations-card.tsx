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
  key: string; label: string; unit?: "minutes" | "hours" | "%"; min: number; max: number; hint?: string;
  /** Kept in seconds, written in minutes. */
  seconds?: true;
  /** Can be left empty: then the server's own value counts. */
  own?: true;
}
interface Switch { key: string; on: string }

const GROUPS: { part: Part; title: string; limits: Limit[]; switches: Switch[] }[] = [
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
      { key: "dispute_hours", label: "How long customers can say that an order never arrived", unit: "hours", min: 1, max: 720 },
    ],
  },
];

type Values = Record<string, number | boolean | null | undefined>;
const valuesOf = (limits: OperationsLimits | undefined, part: Part) => (limits?.[part] ?? {}) as Values;
const written = (limit: Limit, value: Values[string]) => (typeof value === "number" ? String(limit.seconds ? value / 60 : value) : "");

/** What to keep for what was typed: null for the server's own value, undefined when it can't be saved. */
function toKeep(limit: Limit, typed: string): number | null | undefined {
  if (!typed.trim()) return limit.own ? null : undefined;
  const value = Number(typed);
  const kept = limit.seconds ? value * 60 : value;
  return value >= limit.min && value <= limit.max && Number.isInteger(kept) ? kept : undefined;
}

/** How long shops and riders may take, and who hears when it takes longer (`/v1/admin/config/operations`, ADR-0040). */
export function OperationsCard() {
  const api = useApi();
  const can = useCan();
  const qc = useQueryClient();
  const id = useId();
  const stored = useQuery({ queryKey: ["operations-config"], queryFn: () => api.admin.operationsConfig(), ...SAYS_SO });
  /** What was changed here ("shops.accept_seconds" → as typed), and in which version: a newer one must not mix with it. */
  const [draft, setDraft] = useState<{ base: OperationsConfig; typed: Record<string, string | boolean> } | null>(null);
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
  const type = (name: string, value: string | boolean) => {
    save.clear();
    setSavedAs(null);
    setDraft({ base: config, typed: { ...typed, [name]: value } });
  };
  // Only what was changed is written: the rest goes back as it came, also what this page does not know.
  const changes = GROUPS.map(({ part, limits, switches }) => {
    const kept: Values = {};
    for (const limit of limits) {
      const now = typed[`${part}.${limit.key}`];
      if (typeof now === "string") kept[limit.key] = toKeep(limit, now);
    }
    for (const { key } of switches) {
      const now = typed[`${part}.${key}`];
      if (typeof now === "boolean") kept[key] = now;
    }
    return [part, kept] as const;
  });
  const fits = changes.every(([, kept]) => Object.values(kept).every((value) => value !== undefined));
  const publish = () => save.run({ ...config, ...Object.fromEntries(changes.map(([part, kept]) => [part, { ...config[part], ...kept }])) });
  const conflict = save.error instanceof ApiError && save.error.code === "version_conflict";
  const loadAgain = () => { save.clear(); setDraft(null); void stored.refetch(); };

  return (
    <Card className="space-y-6 p-5">
      <div>
        <h2 className="font-semibold">Order watch, shops and riders</h2>
        <p className="text-sm text-muted">
          How long shops and riders may take, and who hears when it takes longer. Version {config.version}.
          {mayChange ? " A change counts within half a minute and is written to the audit log." : " Only a super admin can change it."}
        </p>
      </div>
      {GROUPS.map(({ part, title, limits, switches }) => {
        const values = valuesOf(config, part);
        const defaults = valuesOf(config.defaults, part);
        return (
          <fieldset key={part} disabled={!mayChange || save.busy} className="space-y-4">
            <legend className="mb-2 text-sm font-bold">{title}</legend>
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {limits.filter(({ key }) => values[key] !== undefined).map((limit) => ( // an older server does not have them all
                <LimitField key={limit.key} id={`${id}-${limit.key}`} limit={limit} value={values[limit.key]} counts={defaults[limit.key]}
                  typed={typed[`${part}.${limit.key}`] as string | undefined} onType={(text) => type(`${part}.${limit.key}`, text)} />
              ))}
            </div>
            {switches.length > 0 && (
              <div className="flex flex-col items-start gap-3">
                {switches.map(({ key, on }) => (
                  <Toggle key={key} className="min-h-11" label={on} disabled={!mayChange || save.busy}
                    checked={Boolean(typed[`${part}.${key}`] ?? values[key])} onChange={(value) => type(`${part}.${key}`, value)} />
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
      {mayChange && <Button className="min-h-11" loading={save.busy} disabled={!draft || !fits || conflict} onClick={publish}>Save these settings</Button>}
    </Card>
  );
}

/** `value`: as saved. `counts`: the value that counts now, which is the server's own one while none is saved. */
function LimitField({ id, limit, value, counts, typed, onType }: {
  id: string; limit: Limit; value: Values[string]; counts: Values[string]; typed: string | undefined; onType: (text: string) => void;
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
