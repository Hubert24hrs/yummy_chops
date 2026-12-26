"use client";

import { formatTime, type Restaurant } from "@gudmeal/api-client";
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

/** Filled in once from the shop. When the page reads the shop again, what the owner is typing stays. */
function SettingsForm({ rid, shop }: { rid: string; shop: Restaurant }) {
  const api = useApi();
  const qc = useQueryClient();
  const [hours, setHours] = useState(() => DAYS.map((_, i) => {
    // The form shows a day's first opening time; a second one (after a break) is kept as it is.
    const [range, ...later] = shop.opening_hours.weekly[String(i)] ?? [];
    return range ? { open: range.open, close: range.close, closed: false, later } : { open: "09:00", close: "21:00", closed: true, later };
  }));
  const [prep, setPrep] = useState(shop.avg_prep_minutes);
  const [pickup, setPickup] = useState(shop.supports_pickup);
  const [delivery, setDelivery] = useState(shop.supports_delivery);
  const [description, setDescription] = useState(shop.description);
  const [price, setPrice] = useState(shop.price_level);

  const save = useAction({
    mutationFn: () => api.partner.settings(rid, {
      avg_prep_minutes: prep, supports_pickup: pickup, supports_delivery: delivery, description, price_level: price,
      opening_hours: {
        timezone: "Africa/Lagos", closed_dates: shop.opening_hours.closed_dates ?? [],
        weekly: Object.fromEntries(hours.flatMap((h, i) => (h.closed ? [] : [[String(i), [{ open: h.open, close: h.close }, ...h.later]]]))),
      },
    }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["menu", rid] }),
  });

  return (
    <div className="max-w-2xl space-y-6">
      <h2 className="font-display text-2xl">Settings</h2>
      <LocationCard rid={rid} />
      <Card className="space-y-4 p-5">
        <h3 className="font-semibold">Opening hours (Lagos time)</h3>
        {hours.map((h, i) => (
          <div key={DAYS[i]} className="flex flex-wrap items-center gap-3 text-sm">
            <span className="w-28 font-medium">{DAYS[i]}</span>
            <Toggle checked={!h.closed} label={h.closed ? "Closed" : "Open"} ariaLabel={`${DAYS[i]}: ${h.closed ? "Closed" : "Open"}`} className="min-h-11" onChange={(v) => setHours((all) => all.map((x, j) => (j === i ? { ...x, closed: !v } : x)))} />
            {!h.closed && (
              <>
                <span className="w-32"><Input type="time" value={h.open} aria-label={`${DAYS[i]} opening time`}
                  onChange={(e) => setHours((all) => all.map((x, j) => (j === i ? { ...x, open: e.target.value } : x)))} /></span>
                <span>to</span>
                <span className="w-32"><Input type="time" value={h.close} aria-label={`${DAYS[i]} closing time`}
                  onChange={(e) => setHours((all) => all.map((x, j) => (j === i ? { ...x, close: e.target.value } : x)))} /></span>
                {h.later.length > 0 && <span className="text-muted">and {h.later.map((t) => `${clock(t.open)} to ${clock(t.close)}`).join(", ")}</span>}
              </>
            )}
          </div>
        ))}
        <p className="text-xs text-muted">Closing earlier than opening means you trade past midnight, for example from {clock("16:00")} to {clock("02:00")}.</p>
      </Card>
      <Card className="space-y-4 p-5">
        <Field label="Average preparation time (minutes)" htmlFor="prep">
          <span className="w-32"><Input id="prep" type="number" min={1} max={180} value={prep} onChange={(e) => setPrep(Number(e.target.value))} /></span>
        </Field>
        <Field label="Description" htmlFor="desc"><Input id="desc" value={description} onChange={(e) => setDescription(e.target.value)} maxLength={500} /></Field>
        {price && (
          <Field label="Price level" htmlFor="price" hint="Customers can look for shops by it.">
            <Select id="price" value={price} onChange={(e) => setPrice(Number(e.target.value))} className="max-w-64">
              {PRICE_LEVELS.map((text, i) => <option key={text} value={i + 1}>{"₦".repeat(i + 1)} · {text}</option>)}
            </Select>
          </Field>
        )}
        <div className="flex flex-wrap gap-6">
          <Toggle checked={delivery} onChange={setDelivery} label="Delivery" className="min-h-11" />
          <Toggle checked={pickup} onChange={setPickup} label="Pickup" className="min-h-11" />
        </div>
      </Card>
      {save.error && <ErrorState message={save.error.message} />}
      <div className="flex items-center gap-3">
        <Button className="min-h-11" onClick={() => save.run()} loading={save.isPending}>Save changes</Button>
        <span role="status" className="text-sm text-secondary">{save.isSuccess && "Saved"}</span>
      </div>
    </div>
  );
}
