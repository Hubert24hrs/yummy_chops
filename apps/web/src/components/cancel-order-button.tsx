"use client";

import { Button, Dialog } from "@gudmeal/ui";
import { useState } from "react";

/**
 * "Cancel order", asking first as the app does: cancelling cannot be undone, and a paid order is refunded at once.
 */
export function CancelOrderButton({ shortCode, onConfirm, pending }: { shortCode: string; onConfirm: () => void; pending: boolean }) {
  const [asking, setAsking] = useState(false);
  return (
    <>
      <Button variant="outline" block onClick={() => setAsking(true)} loading={pending}>Cancel order</Button>
      {asking && (
        <Dialog open onClose={() => setAsking(false)} title="Cancel this order?" footer={
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setAsking(false)}>Keep my order</Button>
            <Button onClick={() => { setAsking(false); onConfirm(); }}>Yes, cancel it</Button>
          </div>
        }>
          <p className="text-sm">Order #{shortCode} will be cancelled. This cannot be undone.</p>
        </Dialog>
      )}
    </>
  );
}
