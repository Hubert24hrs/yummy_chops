"use client";

import { Button, Dialog, cn } from "@gudmeal/ui";
import { useState } from "react";
import { LONG_LABEL } from "@/components/order-parts";

/**
 * "Cancel order", asking first as the app does: cancelling cannot be undone, and a paid order is refunded at once.
 * `label`: other words on the button; `thing`: packages are booked, not ordered.
 */
export function CancelOrderButton({ shortCode, onConfirm, pending, thing = "order", label = `Cancel ${thing}` }: {
  shortCode: string; onConfirm: () => void; pending: boolean; thing?: "order" | "booking"; label?: string;
}) {
  const [asking, setAsking] = useState(false);
  const size = cn("min-h-11", LONG_LABEL);
  return (
    <>
      <Button variant="outline" block className={size} onClick={() => setAsking(true)} loading={pending}>{label}</Button>
      {asking && (
        <Dialog open onClose={() => setAsking(false)} title={`Cancel this ${thing}?`} footer={
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="ghost" className={size} onClick={() => setAsking(false)}>Keep my {thing}</Button>
            <Button className={size} onClick={() => { setAsking(false); onConfirm(); }}>Yes, cancel it</Button>
          </div>
        }>
          <p className="text-sm">{thing === "order" ? "Order" : "Booking"} #{shortCode} will be cancelled. This cannot be undone.</p>
        </Dialog>
      )}
    </>
  );
}
