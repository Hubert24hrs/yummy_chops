"use client";

import { formatNaira, nairaToKobo, type GrowthConfig, type PlusPlanConfig } from "@gudmeal/api-client";
import { Button, Card, DataTable, ErrorState, Skeleton, Stat, Toggle } from "@gudmeal/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { NumberField, NumberMissing, allThere } from "@/components/number-field";
import { TryingAgain } from "@/components/trying-again";
import { useApi } from "@/lib/api";
import { READ_ONCE } from "@/lib/asking";
import { useCan } from "@/lib/can";
import { settingsError } from "@/lib/errors";
import { useStep } from "@/lib/step";
import { PromoCodes } from "./promo-codes";

/** A missing number stays missing. */
const whole = (n: number) => Math.max(0, Math.round(n));

const SOURCES: Record<string, string> = { points: "Yummy points", referral: "Friend's welcome gift", referrer: "Thanks for inviting" };

export default function GrowthPage() {
  const api = useApi();
  const qc = useQueryClient();
  const stats = useQuery({ queryKey: ["growth"], queryFn: () => api.admin.growth(), ...READ_ONCE });
  const pricing = useQuery({ queryKey: ["pricing"], queryFn: () => api.admin.pricing() });
  const config = useQuery({ queryKey: ["growth-config"], queryFn: () => api.admin.growthConfig() });
  const [plus, setPlus] = useState<PlusPlanConfig | null>(null);
  const [cfg, setCfg] = useState<GrowthConfig | null>(null);
  useEffect(() => { if (pricing.data?.plus) setPlus(pricing.data.plus); }, [pricing.data]);
  useEffect(() => { if (config.data) setCfg(config.data); }, [config.data]);

  const mayChange = useCan()("config:write");
  const readAgain = (...keys: string[]) => Promise.all(keys.map((key) => qc.invalidateQueries({ queryKey: [key] })));
  const savePlus = useStep((p: PlusPlanConfig) => api.admin.updatePricing({ ...pricing.data!, plus: p }), () => readAgain("pricing", "growth"));
  const saveGrowth = useStep((c: GrowthConfig) => api.admin.saveGrowthConfig(c), () => readAgain("growth-config"));

  const s = stats.data;
  const unread = [pricing, config].filter((q) => q.isError);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-display text-3xl">Growth</h1>
        <p className="text-sm text-muted">
          Promo codes, Yummy Chops Plus, Yummy points, referrals and group orders. Yummy Chops pays for points and referral rewards.
        </p>
      </div>

      {stats.isError && s && <TryingAgain what="These figures" />}
      {!s ? (stats.isFetching ? <Skeleton className="h-28" /> : <ErrorState message={stats.error?.message ?? "Unavailable"} onRetry={() => stats.refetch()} />) : (
        <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <Stat label="Plus members" value={s.plus.active_members.toLocaleString()} hint="In a period they paid for" />
            <Stat label="Ending in 7 days" value={s.plus.ending_in_7_days.toLocaleString()} hint="Reminded once, then renew by paying again" />
            <Stat label="Plus revenue" value={formatNaira(s.plus.revenue_kobo)} hint="Net of VAT, since launch" />
            <Stat label="Yummy points outstanding" value={s.rewards.points_outstanding.toLocaleString()}
              hint={`Worth ${formatNaira(s.rewards.points_outstanding_value_kobo)} in future discounts`} />
          </div>
          <Card className="space-y-3 p-5">
            <h2 className="font-semibold">Rewards</h2>
            <p className="text-sm text-muted">
              {s.rewards.customers_with_points} customers hold points · {s.rewards.referred_customers} joined with a friend&apos;s code ·{" "}
              {s.rewards.referrals_rewarded} of them completed a first order
            </p>
            <DataTable rows={Object.entries(s.rewards.vouchers)} rowKey={([k]) => k} empty="No reward vouchers yet" columns={[
              { key: "s", header: "Voucher", render: ([k]) => SOURCES[k] ?? k },
              { key: "i", header: "Issued", render: ([, v]) => v.issued },
              { key: "u", header: "Used", render: ([, v]) => v.used },
              { key: "v", header: "Value issued", render: ([, v]) => formatNaira(v.value_issued_kobo) },
            ]} />
          </Card>
        </>
      )}

      <PromoCodes />

      {plus && pricing.data && (
        <Card className="space-y-4 p-5">
          <div className="flex items-center justify-between gap-3">
            <h2 className="font-semibold">Yummy Chops Plus plan</h2>
            <Toggle checked={plus.enabled} label={plus.enabled ? "Open for new members" : "Paused"} disabled={!mayChange || savePlus.busy} onChange={(v) => setPlus({ ...plus, enabled: v })} />
          </div>
          <fieldset disabled={!mayChange || savePlus.busy} className="grid min-w-0 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <NumberField label="Price (₦, VAT included)" value={plus.price_kobo / 100} onChange={(n) => setPlus({ ...plus, price_kobo: nairaToKobo(n) })} />
            <NumberField label="Period (days)" value={plus.period_days} onChange={(n) => setPlus({ ...plus, period_days: whole(n) })} />
            <NumberField label="Free delivery from subtotal (₦)" value={plus.free_delivery_min_subtotal_kobo / 100} onChange={(n) => setPlus({ ...plus, free_delivery_min_subtotal_kobo: nairaToKobo(n) })} />
            <NumberField label="Service fee discount (%)" value={plus.service_fee_discount_bps / 100} onChange={(n) => setPlus({ ...plus, service_fee_discount_bps: Math.round(n * 100) })} />
            <NumberField label="Points multiplier" value={plus.points_multiplier} onChange={(n) => setPlus({ ...plus, points_multiplier: whole(n) })} />
            <NumberField label="Reminder before the end (hours)" value={plus.reminder_hours} onChange={(n) => setPlus({ ...plus, reminder_hours: whole(n) })} />
          </fieldset>
          {savePlus.error && <ErrorState message={settingsError(savePlus.error)} />}
          {mayChange && !allThere(plus) && <NumberMissing />}
          {mayChange && <Button className="min-h-11" onClick={() => savePlus.run(plus)} loading={savePlus.busy} disabled={!allThere(plus)}>Publish pricing v{pricing.data.version + 1}</Button>}
          <p className="text-xs text-muted">
            The plan belongs to the prices. {mayChange ? "A change counts for what customers see and pay from then on. The audit log keeps who changed what." : "Only an administrator can change it."}
          </p>
        </Card>
      )}

      {cfg && (
        <Card className="space-y-5 p-5">
          <div>
            <h2 className="font-semibold">Yummy points, referrals and group orders (v{cfg.version})</h2>
            {!mayChange && <p className="text-sm text-muted">Only an administrator can change it.</p>}
          </div>
          <fieldset disabled={!mayChange || saveGrowth.busy} className="min-w-0 space-y-5">
            <section className="space-y-3">
              <Toggle checked={cfg.points_enabled} label="Yummy points" disabled={!mayChange || saveGrowth.busy} onChange={(v) => setCfg({ ...cfg, points_enabled: v })} />
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                <NumberField label="Points per ₦100 spent" value={cfg.points_per_100_naira} onChange={(n) => setCfg({ ...cfg, points_per_100_naira: whole(n) })} />
                <NumberField label="Value of 1 point (₦)" value={cfg.point_value_kobo / 100} onChange={(n) => setCfg({ ...cfg, point_value_kobo: nairaToKobo(n) })} />
                <NumberField label="Redeem in steps of (points)" value={cfg.redeem_step_points} onChange={(n) => setCfg({ ...cfg, redeem_step_points: whole(n) })} />
                <NumberField label="Voucher minimum order (₦)" value={cfg.redeem_min_subtotal_kobo / 100} onChange={(n) => setCfg({ ...cfg, redeem_min_subtotal_kobo: nairaToKobo(n) })} />
                <NumberField label="Voucher valid for (days)" value={cfg.redeem_valid_days} onChange={(n) => setCfg({ ...cfg, redeem_valid_days: whole(n) })} />
              </div>
            </section>
            <section className="space-y-3">
              <Toggle checked={cfg.referrals_enabled} label="Referrals" disabled={!mayChange || saveGrowth.busy} onChange={(v) => setCfg({ ...cfg, referrals_enabled: v })} />
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                <NumberField label="New customer's gift (₦)" value={cfg.referee_reward_kobo / 100} onChange={(n) => setCfg({ ...cfg, referee_reward_kobo: nairaToKobo(n) })} />
                <NumberField label="Reward for inviting (₦)" value={cfg.referrer_reward_kobo / 100} onChange={(n) => setCfg({ ...cfg, referrer_reward_kobo: nairaToKobo(n) })} />
                <NumberField label="Minimum order (₦)" value={cfg.referee_min_subtotal_kobo / 100} onChange={(n) => setCfg({ ...cfg, referee_min_subtotal_kobo: nairaToKobo(n) })} />
                <NumberField label="Rewards per inviter per month" value={cfg.referrer_monthly_cap} onChange={(n) => setCfg({ ...cfg, referrer_monthly_cap: whole(n) })} />
                <NumberField label="Vouchers valid for (days)" value={cfg.referral_valid_days} onChange={(n) => setCfg({ ...cfg, referral_valid_days: whole(n) })} />
              </div>
            </section>
            <section className="space-y-3">
              <Toggle checked={cfg.group_orders_enabled} label="Group orders" disabled={!mayChange || saveGrowth.busy} onChange={(v) => setCfg({ ...cfg, group_orders_enabled: v })} />
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                <NumberField label="People per group (with the host)" value={cfg.group_max_members} onChange={(n) => setCfg({ ...cfg, group_max_members: whole(n) })} />
                <NumberField label="Open for (hours)" value={cfg.group_open_hours} onChange={(n) => setCfg({ ...cfg, group_open_hours: whole(n) })} />
              </div>
            </section>
          </fieldset>
          {saveGrowth.error && <ErrorState message={settingsError(saveGrowth.error)} />}
          {mayChange && !allThere(cfg) && <NumberMissing />}
          {mayChange && <Button className="min-h-11" onClick={() => saveGrowth.run(cfg)} loading={saveGrowth.busy} disabled={!allThere(cfg)}>Save growth settings v{cfg.version + 1}</Button>}
        </Card>
      )}
      {unread[0]?.error && <ErrorState message={unread[0].error.message} onRetry={() => unread.forEach((q) => void q.refetch())} />}
    </div>
  );
}
