"use client";

import { formatWhen, type Restaurant } from "@gudmeal/api-client";
import { Badge, Button } from "@gudmeal/ui";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Dialog } from "@/components/dialog";
import { useAction } from "@/lib/action";
import { useApi } from "@/lib/api";

const PAUSES = [
  { text: "15 minutes", minutes: 15 }, { text: "30 minutes", minutes: 30 }, { text: "1 hour", minutes: 60 }, { text: "2 hours", minutes: 120 },
  { text: "Until I open again", minutes: undefined },
] as const;

/** Whether the shop takes orders. A pause ends by itself, or lasts until somebody opens again. */
export function PauseOrders({ shop }: { shop: Restaurant }) {
  const api = useApi();
  const qc = useQueryClient();
  const [asking, setAsking] = useState(false);
  const save = useAction({
    mutationFn: ({ open, minutes }: { open: boolean; minutes?: (typeof PAUSES)[number]["minutes"] }) => api.partner.setAccepting(shop.id, open, minutes),
    onSuccess: () => {
      setAsking(false);
      // The shop is read with its menu and with the list of shops: an answer from before must not come after this one.
      return Promise.all([["menu", shop.id], ["my-restaurants"]].map((queryKey) => qc.invalidateQueries({ queryKey })));
    },
  });
  const isNew = shop.status === "pending";
  const problem = save.error && <p role="alert" className="basis-full text-sm font-semibold text-danger">{save.error.message}</p>;
  return (
    <div className="flex flex-wrap items-center gap-3">
      <span role="status" className="empty:-mr-3">
        {!shop.is_accepting_orders ? !isNew && <Badge tone="warning">{shop.paused_until ? `Paused until ${formatWhen(shop.paused_until)}` : "Paused"}</Badge>
          : shop.is_open === false ? <Badge>Closed now{shop.next_opening_at && ` · opens ${formatWhen(shop.next_opening_at)}`}</Badge>
          : <Badge tone="success">Accepting orders</Badge>}
      </span>
      {shop.is_accepting_orders ? (
        <Button variant="outline" className="min-h-11" disabled={save.isPending} onClick={() => { save.reset(); setAsking(true); }}>Pause orders</Button>
      ) : (
        <Button className="min-h-11" loading={save.isPending} onClick={() => save.run({ open: true })}>{isNew ? "Open for orders" : "Open again"}</Button>
      )}
      {!asking && problem}
      {asking && (
        <Dialog onClose={() => setAsking(false)} title="Pause orders">
          <div className="space-y-4">
            <p className="text-sm">For how long? Customers can&apos;t order from you until then. Please finish the orders that you have.</p>
            <div className="grid grid-cols-2 gap-2">
              {PAUSES.map(({ text, minutes }) => (
                <Button key={text} variant="outline" className="min-h-11 last:col-span-2" disabled={save.isPending} onClick={() => save.run({ open: false, minutes })}>{text}</Button>
              ))}
            </div>
            {problem}
          </div>
        </Dialog>
      )}
    </div>
  );
}
