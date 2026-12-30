"use client";

import { formatDayLabel, formatNaira, lagosDay, nairaToKobo, type PromoCode } from "@gudmeal/api-client";
import { Badge, Button, Card, DataTable, ErrorState, Field, Input, Select, Skeleton, Toggle } from "@gudmeal/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Dialog, DialogButtons, LONG_LABEL, Refused } from "@/components/dialog";
import { TryingAgain } from "@/components/trying-again";
import { useApi } from "@/lib/api";
import { READ_ONCE } from "@/lib/asking";

const EMPTY = {
  code: "", kind: "fixed" as PromoCode["kind"], value: "", most: "", target: "subtotal" as PromoCode["target"], from: "",
  shop: "", payer: "platform" as PromoCode["funded_by"], ends: "", uses: "", each: "1",
};
type Draft = typeof EMPTY;

/** "20% off the food, at most ₦2,000, on orders from ₦3,000". */
export function inWords(p: Pick<PromoCode, "kind" | "value" | "max_discount_kobo" | "target" | "min_subtotal_kobo">): string {
  const amount = p.kind === "percent" ? `${p.value / 100}%` : formatNaira(p.value);
  return [
    `${amount} off ${p.target === "delivery_fee" ? "the delivery" : "the order"}`,
    p.kind === "percent" && p.max_discount_kobo ? `at most ${formatNaira(p.max_discount_kobo)}` : "",
    p.min_subtotal_kobo ? `on orders from ${formatNaira(p.min_subtotal_kobo)}` : "",
  ].filter(Boolean).join(", ");
}

const kobo = (naira: string) => nairaToKobo(Number(naira) || 0);
const whole = (text: string) => Math.max(0, Math.round(Number(text) || 0));

/** What can't be saved. Nothing in an optional field means that there is no limit, but a 0 would mean that too, and nobody expects it. */
const wrong = (d: Draft, old: PromoCode | null) => ({
  value: old && !d.value ? "Enter a number" : undefined,
  most: d.kind === "percent" && d.most && !(Number(d.most) > 0) ? "More than 0, or nothing" : undefined,
  uses: d.uses && !whole(d.uses) ? "At least 1, or nothing" : undefined,
  each: !d.each ? "Enter a number" : !whole(d.each) ? "At least 1" : undefined,
});

function toBody(d: Draft, old?: PromoCode): Omit<PromoCode, "code" | "used_count"> {
  const rules = {
    kind: d.kind,
    value: d.kind === "percent" ? Math.round((Number(d.value) || 0) * 100) : kobo(d.value),
    max_discount_kobo: d.kind === "percent" && d.most ? kobo(d.most) : null,
    target: d.target,
    min_subtotal_kobo: kobo(d.from),
  };
  return {
    ...rules,
    description: inWords(rules),
    funded_by: d.shop ? d.payer : "platform",
    restaurant_id: d.shop || null,
    starts_at: old?.starts_at ?? null,
    // The whole last day, in Lagos.
    ends_at: d.ends ? new Date(`${d.ends}T23:59:59+01:00`).toISOString() : null,
    usage_limit: whole(d.uses) || null,
    per_customer_limit: whole(d.each),
    is_active: old?.is_active ?? true,
  };
}

const toDraft = (p: PromoCode): Draft => ({
  code: p.code, kind: p.kind, value: String(p.value / 100), most: p.max_discount_kobo ? String(p.max_discount_kobo / 100) : "",
  target: p.target, from: p.min_subtotal_kobo ? String(p.min_subtotal_kobo / 100) : "", shop: p.restaurant_id ?? "",
  payer: p.funded_by, ends: p.ends_at ? lagosDay(new Date(p.ends_at)) : "", uses: p.usage_limit ? String(p.usage_limit) : "",
  each: String(p.per_customer_limit),
});

/** The team's promo codes: what customers type at checkout. */
export function PromoCodes() {
  const api = useApi();
  const qc = useQueryClient();
  const me = useQuery({ queryKey: ["me"], queryFn: () => api.me.get() });
  const mayManage = !!me.data?.permissions.includes("promotions:manage");
  const codes = useQuery({ queryKey: ["promo-codes"], queryFn: () => api.admin.promoCodes(), enabled: mayManage, ...READ_ONCE });
  const shops = useQuery({ queryKey: ["promo-code-shops"], queryFn: () => api.admin.promoCodeShops(), enabled: mayManage });
  const [draft, setDraft] = useState<Draft | null>(null);
  const [changing, setChanging] = useState<PromoCode | null>(null);
  const save = useMutation({
    mutationFn: ({ code, body }: { code: string; body: Omit<PromoCode, "code" | "used_count"> }) => api.admin.savePromoCode(code, body),
    onSuccess: () => { setDraft(null); setChanging(null); qc.invalidateQueries({ queryKey: ["promo-codes"] }); },
  });
  const set = (patch: Partial<Draft>) => setDraft((d) => ({ ...(d ?? EMPTY), ...patch }));
  const shopName = (id: string) => shops.data?.find((s) => s.id === id)?.name ?? id;
  const close = () => { setDraft(null); setChanging(null); };
  const errors = draft ? wrong(draft, changing) : null;
  const taken = !changing && !!draft && !!codes.data?.some((p) => p.code === draft.code.trim().toUpperCase());
  const now = new Date();
  if (!mayManage) return null; // finance and operations read this page, marketing makes the codes

  return (
    <Card className="space-y-4 p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="font-semibold">Promo codes</h2>
          <p className="text-sm text-muted">Customers type them at checkout. A code for one shop also shows as a promotion on that shop.</p>
        </div>
        <Button variant="secondary" className="min-h-11" onClick={() => { save.reset(); setChanging(null); setDraft(EMPTY); }}>New code</Button>
      </div>

      {draft && (
        <Dialog title={changing ? `Change ${changing.code}` : "New promo code"} onClose={close} footer={
          <DialogButtons onClose={close}>
            <Button type="submit" form="promo-code" className={LONG_LABEL} loading={save.isPending}
              disabled={taken || draft.code.trim().length < 3 || !(Number(draft.value) > 0) || Object.values(errors ?? {}).some(Boolean)}>
              {changing ? `Save ${changing.code}` : "Create code"}
            </Button>
          </DialogButtons>
        }>
          <form id="promo-code" className="space-y-4"
            onSubmit={(e) => { e.preventDefault(); save.mutate({ code: draft.code.trim().toUpperCase(), body: toBody(draft, changing ?? undefined) }); }}>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Code" htmlFor="pc-code" error={taken ? "This code exists already: press Change beside it in the list." : undefined}>
                <Input id="pc-code" value={draft.code} disabled={!!changing} maxLength={40} autoComplete="off" onChange={(e) => set({ code: e.target.value.toUpperCase() })} />
              </Field>
              <Field label="Discount" htmlFor="pc-kind">
                <Select id="pc-kind" value={draft.kind} onChange={(e) => set({ kind: e.target.value as Draft["kind"], value: "" })}>
                  <option value="fixed">An amount (₦)</option><option value="percent">A percentage (%)</option>
                </Select>
              </Field>
              <Field label={draft.kind === "percent" ? "Percent off" : "Amount off (₦)"} htmlFor="pc-value" error={errors?.value}>
                <Input id="pc-value" type="number" min={0} max={draft.kind === "percent" ? 100 : undefined} step="any" value={draft.value} onChange={(e) => set({ value: e.target.value })} />
              </Field>
              {draft.kind === "percent" && (
                <Field label="At most (₦, optional)" htmlFor="pc-most" error={errors?.most}><Input id="pc-most" type="number" min={0} value={draft.most} onChange={(e) => set({ most: e.target.value })} /></Field>
              )}
              <Field label="Taken off" htmlFor="pc-target">
                <Select id="pc-target" value={draft.target} onChange={(e) => set({ target: e.target.value as Draft["target"] })}>
                  <option value="subtotal">The order</option><option value="delivery_fee">The delivery</option>
                </Select>
              </Field>
              <Field label="For orders from (₦, optional)" htmlFor="pc-from"><Input id="pc-from" type="number" min={0} value={draft.from} onChange={(e) => set({ from: e.target.value })} /></Field>
              <Field label="Last day (optional)" htmlFor="pc-ends"><Input id="pc-ends" type="date" min={lagosDay()} value={draft.ends} onChange={(e) => set({ ends: e.target.value })} /></Field>
              <Field label="Uses in total (optional)" htmlFor="pc-uses" error={errors?.uses}><Input id="pc-uses" type="number" min={1} value={draft.uses} onChange={(e) => set({ uses: e.target.value })} /></Field>
              <Field label="Uses per customer" htmlFor="pc-each" error={errors?.each}><Input id="pc-each" type="number" min={1} value={draft.each} onChange={(e) => set({ each: e.target.value })} /></Field>
              <Field label="Where" htmlFor="pc-shop">
                <Select id="pc-shop" value={draft.shop} onChange={(e) => set({ shop: e.target.value })}>
                  <option value="">Every shop</option>
                  {shops.data?.map((s) => <option key={s.id} value={s.id}>{s.name}{s.area && `, ${s.area}`}</option>)}
                </Select>
              </Field>
              {draft.shop && (
                <Field label="Who pays for it" htmlFor="pc-payer">
                  <Select id="pc-payer" value={draft.payer} onChange={(e) => set({ payer: e.target.value as Draft["payer"] })}>
                    <option value="platform">Yummy Chops</option><option value="restaurant">The shop</option>
                  </Select>
                </Field>
              )}
            </div>
            {Number(draft.value) > 0 && <p className="text-sm">Customers get: <strong>{inWords(toBody(draft))}</strong></p>}
            <Refused error={save.error} />
          </form>
        </Dialog>
      )}

      {codes.isError && codes.data && <TryingAgain what="This list" />}
      {!codes.data ? (codes.isFetching ? <Skeleton className="h-24" /> : <ErrorState message={codes.error?.message ?? "Unavailable"} onRetry={() => codes.refetch()} />) : (
        <DataTable rows={codes.data} rowKey={(p) => p.code} empty="No promo codes yet" columns={[
          { key: "c", header: "Code", render: (p) => <span className="font-mono text-xs font-bold">{p.code}</span> },
          { key: "g", header: "Gives", render: (p) => <>{inWords(p)}{p.restaurant_id && <span className="block text-xs text-muted">Only at {shopName(p.restaurant_id)}{p.funded_by === "restaurant" ? ", which pays for it" : ""}</span>}</> },
          { key: "u", header: "Used", render: (p) => `${p.used_count}${p.usage_limit ? ` of ${p.usage_limit}` : ""}` },
          { key: "e", header: "Last day", render: (p) => !p.ends_at ? "—" : new Date(p.ends_at) <= now ? <Badge tone="warning">Ended {formatDayLabel(lagosDay(new Date(p.ends_at)))}</Badge> : formatDayLabel(lagosDay(new Date(p.ends_at))) },
          { key: "s", header: "", pinned: true, render: (p) => (
            <div className="flex flex-col items-start gap-2 sm:flex-row sm:items-center sm:justify-end">
              <Toggle checked={p.is_active} label={p.is_active ? "On" : "Off"} ariaLabel={`${p.code} on or off`} disabled={save.isPending}
                onChange={(on) => { const { code, used_count: _, ...body } = p; save.mutate({ code, body: { ...body, is_active: on } }); }} />
              <Button size="sm" variant="secondary" className="min-h-11" aria-label={`Change ${p.code}`} onClick={() => { save.reset(); setChanging(p); setDraft(toDraft(p)); }}>Change</Button>
            </div>
          ) },
        ]} />
      )}
      {!draft && save.error && <ErrorState message={save.error.message} />}
    </Card>
  );
}
