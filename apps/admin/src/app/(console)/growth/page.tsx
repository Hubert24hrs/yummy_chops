"use client";

import { formatNaira, nairaToKobo, type GrowthConfig, type PlusPlanConfig } from "@gudmeal/api-client";
import { Button, Card, DataTable, ErrorState, Field, Input, Skeleton, Stat, Toggle } from "@gudmeal/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { TryingAgain } from "@/components/trying-again";
import { useApi } from "@/lib/api";
import { READ_ONCE } from "@/lib/asking";
import { useCan } from "@/lib/can";
import { settingsError } from "@/lib/errors";
import { useStep } from "@/lib/step";
import { PromoCodes } from "./promo-codes";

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

  const naira = (k: number) => (k / 100).toString();
  const num = (v: string) => Math.max(0, Math.round(Number(v) || 0));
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
            <Field label="Price (₦, VAT included)" htmlFor="pp"><Input id="pp" type="number" value={naira(plus.price_kobo)} onChange={(e) => setPlus({ ...plus, price_kobo: nairaToKobo(Number(e.target.value)) })} /></Field>
            <Field label="Period (days)" htmlFor="pd"><Input id="pd" type="number" value={plus.period_days} onChange={(e) => setPlus({ ...plus, period_days: num(e.target.value) })} /></Field>
            <Field label="Free delivery from subtotal (₦)" htmlFor="pf"><Input id="pf" type="number" value={naira(plus.free_delivery_min_subtotal_kobo)} onChange={(e) => setPlus({ ...plus, free_delivery_min_subtotal_kobo: nairaToKobo(Number(e.target.value)) })} /></Field>
            <Field label="Service fee discount (%)" htmlFor="ps"><Input id="ps" type="number" value={plus.service_fee_discount_bps / 100} onChange={(e) => setPlus({ ...plus, service_fee_discount_bps: Math.round(Number(e.target.value) * 100) })} /></Field>
            <Field label="Points multiplier" htmlFor="pm"><Input id="pm" type="number" value={plus.points_multiplier} onChange={(e) => setPlus({ ...plus, points_multiplier: num(e.target.value) })} /></Field>
            <Field label="Reminder before the end (hours)" htmlFor="pw"><Input id="pw" type="number" value={plus.reminder_hours} onChange={(e) => setPlus({ ...plus, reminder_hours: num(e.target.value) })} /></Field>
          </fieldset>
          {savePlus.error && <ErrorState message={settingsError(savePlus.error)} />}
          {mayChange && <Button className="min-h-11" onClick={() => savePlus.run(plus)} loading={savePlus.busy}>Publish pricing v{pricing.data.version + 1}</Button>}
          <p className="text-xs text-muted">
            The plan is part of pricing{mayChange ? ": changes apply to new quotes and new payments, and are audited." : ". Only an administrator can change it."}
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
                <Field label="Points per ₦100 spent" htmlFor="gp"><Input id="gp" type="number" value={cfg.points_per_100_naira} onChange={(e) => setCfg({ ...cfg, points_per_100_naira: num(e.target.value) })} /></Field>
                <Field label="Value of 1 point (₦)" htmlFor="gv"><Input id="gv" type="number" value={naira(cfg.point_value_kobo)} onChange={(e) => setCfg({ ...cfg, point_value_kobo: nairaToKobo(Number(e.target.value)) })} /></Field>
                <Field label="Redeem in steps of (points)" htmlFor="gs"><Input id="gs" type="number" value={cfg.redeem_step_points} onChange={(e) => setCfg({ ...cfg, redeem_step_points: num(e.target.value) })} /></Field>
                <Field label="Voucher minimum order (₦)" htmlFor="gm"><Input id="gm" type="number" value={naira(cfg.redeem_min_subtotal_kobo)} onChange={(e) => setCfg({ ...cfg, redeem_min_subtotal_kobo: nairaToKobo(Number(e.target.value)) })} /></Field>
                <Field label="Voucher valid for (days)" htmlFor="gd"><Input id="gd" type="number" value={cfg.redeem_valid_days} onChange={(e) => setCfg({ ...cfg, redeem_valid_days: num(e.target.value) })} /></Field>
              </div>
            </section>
            <section className="space-y-3">
              <Toggle checked={cfg.referrals_enabled} label="Referrals" disabled={!mayChange || saveGrowth.busy} onChange={(v) => setCfg({ ...cfg, referrals_enabled: v })} />
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                <Field label="New customer's gift (₦)" htmlFor="rf"><Input id="rf" type="number" value={naira(cfg.referee_reward_kobo)} onChange={(e) => setCfg({ ...cfg, referee_reward_kobo: nairaToKobo(Number(e.target.value)) })} /></Field>
                <Field label="Reward for inviting (₦)" htmlFor="ry"><Input id="ry" type="number" value={naira(cfg.referrer_reward_kobo)} onChange={(e) => setCfg({ ...cfg, referrer_reward_kobo: nairaToKobo(Number(e.target.value)) })} /></Field>
                <Field label="Minimum order (₦)" htmlFor="rm"><Input id="rm" type="number" value={naira(cfg.referee_min_subtotal_kobo)} onChange={(e) => setCfg({ ...cfg, referee_min_subtotal_kobo: nairaToKobo(Number(e.target.value)) })} /></Field>
                <Field label="Rewards per inviter per month" htmlFor="rc"><Input id="rc" type="number" value={cfg.referrer_monthly_cap} onChange={(e) => setCfg({ ...cfg, referrer_monthly_cap: num(e.target.value) })} /></Field>
                <Field label="Vouchers valid for (days)" htmlFor="rv"><Input id="rv" type="number" value={cfg.referral_valid_days} onChange={(e) => setCfg({ ...cfg, referral_valid_days: num(e.target.value) })} /></Field>
              </div>
            </section>
            <section className="space-y-3">
              <Toggle checked={cfg.group_orders_enabled} label="Group orders" disabled={!mayChange || saveGrowth.busy} onChange={(v) => setCfg({ ...cfg, group_orders_enabled: v })} />
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                <Field label="People per group (with the host)" htmlFor="go"><Input id="go" type="number" value={cfg.group_max_members} onChange={(e) => setCfg({ ...cfg, group_max_members: num(e.target.value) })} /></Field>
                <Field label="Open for (hours)" htmlFor="gh"><Input id="gh" type="number" value={cfg.group_open_hours} onChange={(e) => setCfg({ ...cfg, group_open_hours: num(e.target.value) })} /></Field>
              </div>
            </section>
          </fieldset>
          {saveGrowth.error && <ErrorState message={settingsError(saveGrowth.error)} />}
          {mayChange && <Button className="min-h-11" onClick={() => saveGrowth.run(cfg)} loading={saveGrowth.busy}>Save growth settings v{cfg.version + 1}</Button>}
        </Card>
      )}
      {unread[0]?.error && <ErrorState message={unread[0].error.message} onRetry={() => unread.forEach((q) => void q.refetch())} />}
    </div>
  );
}
