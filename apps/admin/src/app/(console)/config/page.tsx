"use client";

import { formatNaira, nairaToKobo, type PricingConfig } from "@gudmeal/api-client";
import { Button, Card, ErrorState, Skeleton, Toggle } from "@gudmeal/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type ReactNode } from "react";
import { Dialog, DialogButtons, LONG_LABEL } from "@/components/dialog";
import { NumberField, NumberMissing, allThere } from "@/components/number-field";
import { useApi } from "@/lib/api";
import { useCan } from "@/lib/can";
import { settingsError } from "@/lib/errors";
import { useStep } from "@/lib/step";
import { OperationsCard } from "./operations-card";
import { RefundRulesCard, rulesFit } from "./refund-rules-card";

const SIZES = ["small", "medium", "large"] as const;
const SIZE_NAMES = { small: "Small", medium: "Medium", large: "Large" };

function PriceCard({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <Card className="space-y-4 p-5">
      <div>
        <h2 className="font-semibold">{title}</h2>
        {note && <p className="text-sm text-muted">{note}</p>}
      </div>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">{children}</div>
    </Card>
  );
}

function Naira({ label, kobo, onChange }: { label: string; kobo: number; onChange: (kobo: number) => void }) {
  return <NumberField label={label} value={kobo / 100} onChange={(naira) => onChange(nairaToKobo(naira))} />;
}

function Percent({ label, bps, onChange }: { label: string; bps: number; onChange: (bps: number) => void }) {
  return <NumberField label={label} step={0.5} value={bps / 100} onChange={(percent) => onChange(Math.round(percent * 100))} />;
}

/** What a trip costs with these prices. Only a guide for the team: a real price comes from the server (`pricing.py`). */
function example({ delivery: d, rider_pay: r }: PricingConfig): string {
  const road = 5 * Number(d.road_factor);
  const rider = Math.max(r.min_kobo, r.base_kobo + r.per_km_kobo * road);
  const fee = Math.max(rider, Math.min(d.max_kobo, Math.max(d.min_kobo, d.base_kobo + d.per_km_kobo * road)));
  return `Example: for a shop 5 km away (about ${road.toFixed(1)} km by road) the customer pays about ${formatNaira(Math.round(fee / 5_000) * 5_000)} for delivery and the rider gets about ${formatNaira(Math.round(rider))}.`;
}

export default function ConfigPage() {
  const api = useApi();
  const can = useCan();
  const qc = useQueryClient();
  const pricing = useQuery({ queryKey: ["pricing"], queryFn: () => api.admin.pricing() });
  const flags = useQuery({ queryKey: ["flags"], queryFn: () => api.admin.flags() });
  const [cfg, setCfg] = useState<PricingConfig | null>(null);
  useEffect(() => { if (pricing.data) setCfg(pricing.data); }, [pricing.data]);
  const [savedAs, setSavedAs] = useState<number | null>(null);
  const [asking, setAsking] = useState(false); // whether a commission of 0 % is meant
  const save = useStep((c: PricingConfig) => api.admin.updatePricing(c), (saved) => {
    setSavedAs(saved.version);
    return qc.invalidateQueries({ queryKey: ["pricing"] });
  });
  const flag = useMutation({
    mutationFn: ({ key, enabled }: { key: string; enabled: boolean }) => api.admin.setFlag(key, enabled),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["flags"] }),
  });

  if (pricing.error && !cfg) return <ErrorState message={pricing.error.message} onRetry={() => pricing.refetch()} />;
  if (!cfg) return <Skeleton className="h-96" />;
  const mayChange = can("config:write");
  const missing = !allThere({ ...cfg, refunds: null }); // the refund rules say themselves what is wrong with them
  const publish = () => { setAsking(false); save.run(cfg); };
  const noCommission = cfg.default_commission_bps === 0 && pricing.data?.default_commission_bps !== 0;
  const mayOpen = can("flags:write");
  const set = (patch: Partial<PricingConfig>) => { save.clear(); setSavedAs(null); setCfg({ ...cfg, ...patch }); };
  const setDelivery = (patch: Partial<PricingConfig["delivery"]>) => set({ delivery: { ...cfg.delivery, ...patch } });
  const setRider = (patch: Partial<PricingConfig["rider_pay"]>) => set({ rider_pay: { ...cfg.rider_pay, ...patch } });
  const setParcel = (patch: Partial<PricingConfig["parcel"]>) => set({ parcel: { ...cfg.parcel, ...patch } });

  return (
    <div tabIndex={-1} className="space-y-6 outline-none">
      <div>
        <h1 className="font-display text-3xl">Configuration</h1>
        <p className="text-sm text-muted">
          Pricing version {cfg.version}. {mayChange
            ? "What you publish counts for all prices that customers see from then on, and for all refunds from then on, also of older orders. The audit log keeps who changed what."
            : "Only an administrator can change it."}
        </p>
      </div>
      <fieldset disabled={!mayChange || save.busy} className="min-w-0 space-y-6">
        <PriceCard title="Orders from shops">
          <Percent label="Commission from shops (%)" bps={cfg.default_commission_bps} onChange={(v) => set({ default_commission_bps: v })} />
          <Percent label="Service fee (%)" bps={cfg.service_fee_bps} onChange={(v) => set({ service_fee_bps: v })} />
          <Percent label="VAT on platform fees (%)" bps={cfg.vat_bps} onChange={(v) => set({ vat_bps: v })} />
          <Naira label="Lowest service fee (₦)" kobo={cfg.service_fee_min_kobo} onChange={(v) => set({ service_fee_min_kobo: v })} />
          <Naira label="Highest service fee (₦)" kobo={cfg.service_fee_max_kobo} onChange={(v) => set({ service_fee_max_kobo: v })} />
          <Naira label="A small order is below (₦)" kobo={cfg.small_order_threshold_kobo} onChange={(v) => set({ small_order_threshold_kobo: v })} />
          <Naira label="Small-order fee (₦)" kobo={cfg.small_order_fee_kobo} onChange={(v) => set({ small_order_fee_kobo: v })} />
        </PriceCard>
        <PriceCard title="Delivery of shop orders" note={allThere([cfg.delivery, cfg.rider_pay]) ? example(cfg) : undefined}>
          <Naira label="Delivery: start (₦)" kobo={cfg.delivery.base_kobo} onChange={(v) => setDelivery({ base_kobo: v })} />
          <Naira label="Delivery: each km by road (₦)" kobo={cfg.delivery.per_km_kobo} onChange={(v) => setDelivery({ per_km_kobo: v })} />
          <Naira label="Lowest delivery fee (₦)" kobo={cfg.delivery.min_kobo} onChange={(v) => setDelivery({ min_kobo: v })} />
          <Naira label="Highest delivery fee (₦)" kobo={cfg.delivery.max_kobo} onChange={(v) => setDelivery({ max_kobo: v })} />
          <Naira label="Rider pay: start (₦)" kobo={cfg.rider_pay.base_kobo} onChange={(v) => setRider({ base_kobo: v })} />
          <Naira label="Rider pay: each km by road (₦)" kobo={cfg.rider_pay.per_km_kobo} onChange={(v) => setRider({ per_km_kobo: v })} />
          <Naira label="Rider pay: lowest (₦)" kobo={cfg.rider_pay.min_kobo} onChange={(v) => setRider({ min_kobo: v })} />
        </PriceCard>
        <PriceCard title="Packages" note="A rider gets the pay for the distance, as above, and the extra for the size.">
          {SIZES.map((size) => (
            <Naira key={size} label={`${SIZE_NAMES[size]} package: start (₦)`} kobo={cfg.parcel.base_by_size_kobo[size]}
              onChange={(v) => setParcel({ base_by_size_kobo: { ...cfg.parcel.base_by_size_kobo, [size]: v } })} />
          ))}
          <Naira label="Package: each km by road (₦)" kobo={cfg.parcel.per_km_kobo} onChange={(v) => setParcel({ per_km_kobo: v })} />
          <Naira label="Lowest package price (₦)" kobo={cfg.parcel.min_kobo} onChange={(v) => setParcel({ min_kobo: v })} />
          <Naira label="Highest package price (₦)" kobo={cfg.parcel.max_kobo} onChange={(v) => setParcel({ max_kobo: v })} />
          <Naira label="Booking fee (₦)" kobo={cfg.parcel.service_fee_kobo} onChange={(v) => setParcel({ service_fee_kobo: v })} />
          {SIZES.map((size) => (
            <Naira key={size} label={`Extra for the rider, ${size} (₦)`} kobo={cfg.parcel.rider_bonus_by_size_kobo[size]}
              onChange={(v) => setParcel({ rider_bonus_by_size_kobo: { ...cfg.parcel.rider_bonus_by_size_kobo, [size]: v } })} />
          ))}
        </PriceCard>
        <Card className="space-y-4 p-5">
          <div>
            <h2 className="font-semibold">Delivery zones</h2>
            <p className="text-sm text-muted">
              The busy-time factor makes delivery dearer for customers in a zone: 1 is the usual price, 1.5 is half as much again, and 3 is the most. What riders get stays the same.
            </p>
          </div>
          {cfg.zones.map((z, i) => (
            <div key={z.id} className="flex flex-wrap items-end gap-x-4 gap-y-2 text-sm">
              <p className="w-48 self-center font-medium">{z.name}<span className="block font-normal text-muted">{z.radius_km} km around its middle</span></p>
              <div className="w-36">
                <NumberField label="Busy-time factor" about={z.name} step={0.1} min={1} max={3} value={z.surge_bps / 10_000}
                  onChange={(factor) => set({ zones: cfg.zones.map((x, j) => (j === i ? { ...x, surge_bps: Math.round(factor * 10_000) } : x)) })} />
              </div>
              <Toggle className="min-h-11" checked={z.is_active} label={z.is_active ? "Active" : "Paused"} disabled={!mayChange || save.busy}
                onChange={(v) => set({ zones: cfg.zones.map((x, j) => (j === i ? { ...x, is_active: v } : x)) })} />
            </div>
          ))}
        </Card>
        {cfg.refunds?.rules && <RefundRulesCard rules={cfg.refunds.rules} disabled={!mayChange || save.busy} onChange={(rules) => set({ refunds: { ...cfg.refunds, rules } })} />}
      </fieldset>
      {save.error && <ErrorState message={settingsError(save.error)} />}
      {savedAs !== null && !save.busy && <p role="status" className="text-sm font-semibold">Saved as version {savedAs}.</p>}
      {mayChange && missing && <NumberMissing />}
      {mayChange && !rulesFit(cfg.refunds) && <p className="text-sm font-semibold text-danger">Enter whole numbers from 0 to 100 in the refund rules.</p>}
      {mayChange && (
        <Button className="min-h-11" onClick={() => (noCommission ? setAsking(true) : publish())} loading={save.busy} disabled={missing || !rulesFit(cfg.refunds)}>
          Publish pricing v{cfg.version + 1}
        </Button>
      )}
      {asking && (
        <Dialog title="Publish a commission of 0 %?" onClose={() => setAsking(false)} footer={
          <DialogButtons onClose={() => setAsking(false)}><Button className={LONG_LABEL} onClick={publish}>Publish 0 %</Button></DialogButtons>
        }>
          <p className="text-sm">Shops without a commission of their own then pay nothing.</p>
        </Dialog>
      )}
      <OperationsCard />
      <Card className="space-y-3 p-5">
        <div>
          <h2 className="font-semibold">Open or closed</h2>
          <p className="text-sm text-muted">These work at once, for everybody.{!mayOpen && " Only an administrator can change them."}</p>
        </div>
        {flags.error && <ErrorState message={flags.error.message} onRetry={() => flags.refetch()} />}
        {flag.error && <ErrorState message={settingsError(flag.error)} />}
        {Object.values(flags.data ?? {}).map((f) => (
          <div key={f.key} className="flex items-center justify-between gap-6 text-sm">
            <span><strong>{f.name}</strong><span className="block text-muted">{f.description}</span></span>
            <Toggle checked={f.enabled} ariaLabel={f.name} label={f.enabled ? "Open" : "Closed"} disabled={flag.isPending || !mayOpen} onChange={(v) => flag.mutate({ key: f.key, enabled: v })} />
          </div>
        ))}
      </Card>
    </div>
  );
}
