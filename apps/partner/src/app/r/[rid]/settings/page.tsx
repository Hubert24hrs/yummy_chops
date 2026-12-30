"use client";

import { formatDayLabel, formatTime, lagosDay, type Restaurant } from "@gudmeal/api-client";
import { Button, Card, ErrorState, Field, Input, Select, Skeleton, Toggle } from "@gudmeal/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { use, useState } from "react";
import { useAction } from "@/lib/action";
import { useApi } from "@/lib/api";
import { LocationCard } from "./location-card";

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
/** From ₦ to ₦₦₦₦. */
const PRICE_LEVELS = ["Low prices", "Average prices", "Higher prices", "Top prices"];
/** "17:00", as opening hours are kept, in the words of the rest of the site: "5:00 PM". */
const clock = (time: string) => formatTime(`2000-01-01T${time}:00+01:00`);

export default function SettingsPage({ params }: { params: Promise<{ rid: string }> }) {
  const { rid } = use(params);
  const api = useApi();
  const menu = useQuery({ queryKey: ["menu", rid], queryFn: () => api.partner.menu(rid) });
  if (menu.isLoading) return <Skeleton className="h-96" />;
  if (!menu.data) return <ErrorState message={(menu.error as Error | null)?.message ?? "Settings unavailable"} onRetry={() => menu.refetch()} />;
  return <SettingsForm key={rid} rid={rid} shop={menu.data.restaurant} />;
}

/** Every day once, in order. Those that are over don't matter any more. */
const fromToday = (days: string[]) => [...new Set(days)].filter((day) => day >= lagosDay()).sort();
/** One year is enough, and the list needs no year then. */
const lastDay = () => lagosDay(new Date(), 365);

const filledIn = (shop: Restaurant) => ({
  hours: DAYS.map((_, i) => {
    // The form shows a day's first opening time; a second one (after a break) is kept as it is.
    const [range, ...later] = shop.opening_hours.weekly[String(i)] ?? [];
    return range ? { open: range.open, close: range.close, closed: false, later } : { open: "09:00", close: "21:00", closed: true, later };
  }),
  closedDays: fromToday(shop.opening_hours.closed_dates ?? []),
  /** One that is chosen, but not in the list yet. */
  day: "",
  prep: String(shop.avg_prep_minutes),
  pickup: shop.supports_pickup, delivery: shop.supports_delivery, description: shop.description, price: shop.price_level,
});
type Form = ReturnType<typeof filledIn>;

/** What can't be saved like this, by the id of its field, from the top of the page to its end. */
function problemsIn({ hours, day, prep, delivery, pickup }: Form) {
  const found: Record<string, string> = {};
  hours.forEach((h, i) => {
    if (!h.closed && !h.open) found[`open-${i}`] = `Give ${DAYS[i]} an opening time`;
    if (!h.closed && !h.close) found[`close-${i}`] = `Give ${DAYS[i]} a closing time`;
  });
  if (day) found.day = day < lagosDay() || day > lastDay() ? "Choose a day within the next 12 months" : "Press Add to keep this day, or empty the field";
  if (!Number.isInteger(Number(prep)) || Number(prep) < 1 || Number(prep) > 180) found.prep = "Give a preparation time from 1 to 180 minutes";
  if (!delivery && !pickup) found.ways = "Keep delivery or pickup on. To stop orders for a while, pause your shop.";
  return found;
}

/** Filled in once from the shop. When the page reads the shop again, what the owner is typing stays. */
function SettingsForm({ rid, shop }: { rid: string; shop: Restaurant }) {
  const api = useApi();
  const qc = useQueryClient();
  const [form, setForm] = useState(() => filledIn(shop));
  const change = (part: Partial<Form>) => setForm((old) => ({ ...old, ...part }));
  const changeDay = (i: number, part: Partial<Form["hours"][number]>) => change({ hours: form.hours.map((h, j) => (j === i ? { ...h, ...part } : h)) });
  /** Nothing is called wrong while somebody still types: only after a press that could not go on. */
  const [tried, setTried] = useState(false);
  const problems = tried ? problemsIn(form) : {};

  const save = useAction({
    mutationFn: ({ hours, closedDays, prep, pickup, delivery, description, price }: Form) => api.partner.settings(rid, {
      avg_prep_minutes: Number(prep), supports_pickup: pickup, supports_delivery: delivery, description, price_level: price,
      opening_hours: {
        timezone: "Africa/Lagos", closed_dates: fromToday(closedDays),
        weekly: Object.fromEntries(hours.flatMap((h, i) => (h.closed ? [] : [[String(i), [{ open: h.open, close: h.close }, ...h.later]]]))),
      },
    }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["menu", rid] }),
  });
  const submit = () => {
    const [first] = Object.keys(problemsIn(form));
    setTried(!!first);
    if (first) document.getElementById(first)?.focus(); // it may be far above the button
    else save.run(form);
  };
  const addDay = () => {
    if (form.day < lagosDay() || form.day > lastDay()) setTried(true);
    else change({ closedDays: fromToday([...form.closedDays, form.day]), day: "" });
  };

  return (
    <div className="max-w-2xl space-y-6">
      <h2 className="font-display text-2xl">Settings</h2>
      <LocationCard rid={rid} />
      <Card className="space-y-4 p-5">
        <h3 className="font-semibold">Opening hours (Lagos time)</h3>
        {form.hours.map((h, i) => (
          <div key={DAYS[i]} className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
            <span className="w-28 font-medium">{DAYS[i]}</span>
            <Toggle checked={!h.closed} label={h.closed ? "Closed" : "Open"} ariaLabel={`${DAYS[i]}: ${h.closed ? "Closed" : "Open"}`} className="min-h-11" onChange={(open) => changeDay(i, { closed: !open })} />
            {!h.closed && (
              <>
                {/* On a phone this is the day's second line. */}
                <span className="flex w-72 max-w-full items-center gap-2">
                  <Input id={`open-${i}`} type="time" value={h.open} className="min-w-0 flex-1" aria-label={`${DAYS[i]} opening time`} aria-invalid={!!problems[`open-${i}`]}
                    onChange={(e) => changeDay(i, { open: e.target.value })} />
                  <span>to</span>
                  <Input id={`close-${i}`} type="time" value={h.close} className="min-w-0 flex-1" aria-label={`${DAYS[i]} closing time`} aria-invalid={!!problems[`close-${i}`]}
                    onChange={(e) => changeDay(i, { close: e.target.value })} />
                </span>
                {h.later.length > 0 && <span className="text-muted">and {h.later.map((t) => `${clock(t.open)} to ${clock(t.close)}`).join(", ")}</span>}
              </>
            )}
            {["open", "close"].map((end) => problems[`${end}-${i}`] && (
              <p key={end} role="alert" className="basis-full text-xs font-medium text-danger">{problems[`${end}-${i}`]}</p>
            ))}
          </div>
        ))}
        <p className="text-xs text-muted">Closing earlier than opening means you trade past midnight, for example from {clock("16:00")} to {clock("02:00")}.</p>
      </Card>
      <Card className="space-y-3 p-5">
        <Field label="Days you are closed" htmlFor="day" error={problems.day} hint="Public holidays and days off. Customers can't order for these days.">
          <div className="flex gap-2">
            <Input id="day" type="date" min={lagosDay()} max={lastDay()} value={form.day} className="min-w-0 max-w-44" aria-invalid={!!problems.day}
              onChange={(e) => change({ day: e.target.value })} />
            <Button variant="outline" className="min-h-11" disabled={!form.day} onClick={addDay}>Add</Button>
          </div>
        </Field>
        {form.closedDays.length > 0 && (
          <ul aria-label="Days you are closed" className="divide-y divide-border text-sm">
            {form.closedDays.map((day) => (
              <li key={day} className="flex items-center justify-between gap-3">
                {formatDayLabel(day)}
                <Button variant="ghost" className="min-h-11" aria-label={`Remove ${formatDayLabel(day)}`}
                  onClick={() => change({ closedDays: form.closedDays.filter((other) => other !== day) })}>Remove</Button>
              </li>
            ))}
          </ul>
        )}
      </Card>
      <Card className="space-y-4 p-5">
        <Field label="Average preparation time (minutes)" htmlFor="prep" error={problems.prep}>
          <span className="w-32"><Input id="prep" type="number" min={1} max={180} value={form.prep} aria-invalid={!!problems.prep} onChange={(e) => change({ prep: e.target.value })} /></span>
        </Field>
        <Field label="Description" htmlFor="desc"><Input id="desc" value={form.description} onChange={(e) => change({ description: e.target.value })} maxLength={500} /></Field>
        {form.price && (
          <Field label="Price level" htmlFor="price" hint="Customers can look for shops by it.">
            <Select id="price" value={form.price} onChange={(e) => change({ price: Number(e.target.value) })} className="max-w-64">
              {PRICE_LEVELS.map((text, i) => <option key={text} value={i + 1}>{"₦".repeat(i + 1)} · {text}</option>)}
            </Select>
          </Field>
        )}
        <div id="ways" role="group" aria-label="How customers get their orders" tabIndex={-1} className="flex flex-wrap gap-x-6">
          <Toggle checked={form.delivery} onChange={(delivery) => change({ delivery })} label="Delivery" className="min-h-11" />
          <Toggle checked={form.pickup} onChange={(pickup) => change({ pickup })} label="Pickup" className="min-h-11" />
          {problems.ways && <p role="alert" className="basis-full text-xs font-medium text-danger">{problems.ways}</p>}
        </div>
      </Card>
      {save.error && <ErrorState message={save.error.message} />}
      <div className="flex items-center gap-3">
        <Button className="min-h-11" onClick={submit} loading={save.isPending}>Save changes</Button>
        {/* Only for as long as the page still shows what was saved. */}
        <span role="status" className="text-sm text-secondary">{save.isSuccess && save.variables === form && "Saved"}</span>
      </div>
    </div>
  );
}
