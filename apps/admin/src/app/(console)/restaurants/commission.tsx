"use client";

import type { Restaurant } from "@gudmeal/api-client";
import { Field, Input } from "@gudmeal/ui";
import { useState } from "react";
import { ReasonButton } from "@/components/reason-button";
import { useApi } from "@/lib/api";
import { useCan } from "@/lib/can";
import { shopName } from "./shop-status";

/** What somebody typed ("12.5", "12,5" or "12.5%"), as the server keeps it. Empty: the standard one. Undefined: it can't be right. */
function toBps(typed: string): number | null | undefined {
  const wanted = typed.replace("%", "").replace(",", ".").trim();
  const percent = Number(wanted);
  return wanted === "" ? null : percent >= 0 && percent <= 50 ? Math.round(percent * 100) : undefined;
}

/** What we keep of a shop's sales. Only an administrator can change it. */
export function Commission({ shop }: { shop: Restaurant }) {
  const api = useApi();
  const can = useCan();
  const now = shop.commission_bps === null ? "" : String(shop.commission_bps / 100);
  const [typed, setTyped] = useState(now);
  const bps = toBps(typed);
  const field = `commission-${shop.id}`;
  return (
    <div tabIndex={-1} className="max-w-60 space-y-1 outline-none">
      <p>{now ? `${now}%` : "Standard"}</p>
      {can("config:write") && (
        <ReasonButton label="Change" about={`the commission of ${shopName(shop)}`} title={`Change the commission of ${shop.name}?`} action="Change it" ready={bps !== undefined}
          onOpen={() => setTyped(now)} send={(reason) => api.admin.setCommission(shop.id, bps ?? null, reason)}>
          <Field label="Commission (%)" htmlFor={field} hint="Empty: the standard one, from the Configuration page." error={bps === undefined ? "A commission is a number from 0 to 50." : undefined}>
            <Input id={field} inputMode="decimal" autoComplete="off" value={typed} aria-invalid={bps === undefined} onChange={(e) => setTyped(e.target.value)} />
          </Field>
          <p>{shop.business_id ? `It counts for all branches of ${shop.name}` : "It counts"}, for orders from now on.</p>
        </ReasonButton>
      )}
    </div>
  );
}
