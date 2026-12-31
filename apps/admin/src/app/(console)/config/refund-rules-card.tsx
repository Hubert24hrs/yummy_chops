"use client";

import type { PricingConfig, RefundRule } from "@gudmeal/api-client";
import { Card, Field, Input, Select, Toggle } from "@gudmeal/ui";
import { useId } from "react";
import { BEARER } from "@/lib/refunds";

type Rules = NonNullable<PricingConfig["refunds"]>["rules"];
type Percent = Exclude<keyof RefundRule, "liability" | "auto">;

/** The reasons for a refund, in the server's words (`IN_WORDS` in its domain/refunds.py). */
const REASONS: Record<string, string> = {
  customer_cancelled: "Cancelled before the shop accepted", cancelled_after_accept: "Cancelled after the shop accepted",
  shop_rejected: "The shop could not take it", shop_timeout: "The shop did not answer in time", shop_cannot_fulfil: "The shop could not finish it",
  no_rider: "No rider was found", cancelled_after_preparation: "Cancelled after it was prepared", not_delivered: "It never arrived",
  missing_item: "Something was missing", wrong_item: "The wrong thing came", quality: "Bad or spoiled", damaged: "Damaged on the way",
  late_delivery: "It came very late", other: "Something else",
  duplicate_payment: "Paid twice", late_payment: "Paid after it was cancelled", payment_mismatch: "Another amount than was asked for",
  chargeback: "The customer's bank took it back",
};
/** The customer, the shop or the clock ends the order. All other reasons are given by our team, and then somebody always has to agree. */
const WITHOUT_US = ["customer_cancelled", "cancelled_after_accept", "shop_rejected", "shop_timeout", "shop_cannot_fulfil", "no_rider"];
/** The order ends without ever being completed: the server refuses to give back less than everything. */
const ENDS = [...WITHOUT_US, "cancelled_after_preparation", "not_delivered"];
/** A payment that no order needs: all of it goes back by itself, whatever else its rule says. */
const EXTRA_PAYMENT = ["duplicate_payment", "late_payment", "payment_mismatch"];

const BACK: [key: Percent, label: string][] = [["food", "Items back (%)"], ["delivery", "Delivery back (%)"], ["fees", "Fees back (%)"]];
const PAID: [key: Percent, label: string][] = [["pay_shop", "The shop still gets (%)"], ["pay_rider", "The rider still gets (%)"]];

/** What can't be changed for a reason, or would change nothing. A reason that is newer than this page has it all. */
function fixed(reason: string, key: keyof RefundRule): boolean {
  if (!(reason in REASONS)) return false;
  if (EXTRA_PAYMENT.includes(reason)) return true;
  if (key === "liability") return false;
  if (key === "auto") return !WITHOUT_US.includes(reason);
  const back = BACK.some(([part]) => part === key);
  return ENDS.includes(reason) ? back : !back; // of a completed order the shop and the rider were paid already
}

const fits = (percent: number) => Number.isInteger(percent) && percent >= 0 && percent <= 100;
/** Whether these rules can be saved. */
export const rulesFit = (refunds: PricingConfig["refunds"]): boolean =>
  Object.values(refunds?.rules ?? {}).every((rule) => [...BACK, ...PAID].every(([key]) => fits(rule[key])));

/** What goes back for each reason, and who bears it (ADR-0041). Part of the prices: saved with them, and in their fieldset. */
export function RefundRulesCard({ rules, disabled, onChange }: { rules: Rules; disabled: boolean; onChange: (rules: Rules) => void }) {
  const known = Object.keys(REASONS).filter((reason) => rules[reason]);
  const newer = Object.keys(rules).filter((reason) => !(reason in REASONS));
  return (
    <Card className="space-y-6 p-5">
      <div className="space-y-2 text-sm text-muted">
        <h2 className="text-base font-semibold text-text">Refund rules</h2>
        <p>
          What goes back for each reason, in percent of what the customer paid for it. VAT goes back with the delivery and the fees that it was charged on.
          When an order ends early, the shop and the rider can still get a part of what they would have earned; a shop that bears the refund gets nothing.
        </p>
        <p>
          Some fields are switched off. A customer whose order never came always gets everything back. For a completed order the shop and the rider were paid already.
          And what our team asks for always waits until somebody who looks after the money agrees.
        </p>
      </div>
      {[...known, ...newer].map((reason) => (
        <Rule key={reason} reason={reason} rule={rules[reason]!} disabled={disabled} onChange={(patch) => onChange({ ...rules, [reason]: { ...rules[reason]!, ...patch } })} />
      ))}
    </Card>
  );
}

function Rule({ reason, rule, disabled, onChange }: { reason: string; rule: RefundRule; disabled: boolean; onChange: (patch: Partial<RefundRule>) => void }) {
  const id = useId();
  const name = REASONS[reason] ?? reason.replaceAll("_", " ");
  if (reason === "chargeback") {
    return <div className="text-sm"><h3 className="font-bold">{name}</h3><p className="text-muted">The bank decides how much, and Yummy Chops bears it.</p></div>;
  }
  const percent = ([key, label]: [Percent, string]) => (
    <Field key={key} label={label} htmlFor={`${id}-${key}`} error={fits(rule[key]) ? undefined : "0 to 100"}>
      <Input id={`${id}-${key}`} type="number" inputMode="numeric" min={0} max={100} step={1} disabled={fixed(reason, key)} aria-invalid={!fits(rule[key])}
        value={Number.isNaN(rule[key]) ? "" : rule[key]} onChange={(e) => onChange({ [key]: e.target.value === "" ? NaN : Number(e.target.value) })} />
    </Field>
  );
  return (
    <fieldset className="min-w-0 text-sm">
      <legend className="mb-2 font-bold">{name}</legend>
      {EXTRA_PAYMENT.includes(reason) && <p className="mb-2 text-muted">All of it goes back at once, and Yummy Chops bears it.</p>}
      {/* "Who bears it" is wider than the numbers: "Yummy Chops" has to fit. */}
      <div className="grid grid-cols-2 items-end gap-3 sm:grid-cols-3 xl:grid-cols-[repeat(3,minmax(0,1fr))_11rem_repeat(3,minmax(0,1fr))]">
        {BACK.map(percent)}
        <div className="col-span-2 sm:col-span-1">
          <Field label="Who bears it" htmlFor={`${id}-who`}>
            <Select id={`${id}-who`} value={rule.liability} disabled={fixed(reason, "liability")} onChange={(e) => onChange({ liability: e.target.value as RefundRule["liability"] })}>
              {Object.entries(BEARER).map(([key, who]) => <option key={key} value={key}>{who}</option>)}
            </Select>
          </Field>
        </div>
        {PAID.map(percent)}
        <Toggle className="min-h-11" label="Without asking anybody" checked={rule.auto} disabled={disabled || fixed(reason, "auto")} onChange={(auto) => onChange({ auto })} />
      </div>
    </fieldset>
  );
}
