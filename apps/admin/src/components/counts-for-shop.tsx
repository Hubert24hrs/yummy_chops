"use client";

import { formatWhen, type Order } from "@gudmeal/api-client";
import { Button } from "@gudmeal/ui";
import { useRef } from "react";
import { LONG_LABEL, Refused } from "@/components/dialog";
import { ReasonButton } from "@/components/reason-button";
import { useApi } from "@/lib/api";
import { useReadAgain, useStep } from "@/lib/step";

/** Whether an order counts in its shop's figures and score, and changing that: somebody of us looked into it, and it was not
 * the shop's fault. `left`: that it is left out, by whom and why. */
export function CountsForShop({ id, code, left, label = "Leave out" }: { id: string; code: string; left: Order["not_counted"]; label?: string }) {
  const api = useApi();
  const readAgain = useReadAgain();
  const box = useRef<HTMLDivElement>(null);
  const again = useStep(() => api.admin.excludeFromScore(id, false), async () => {
    await readAgain();
    box.current?.focus(); // the button is another one now
  });
  return (
    <div ref={box} tabIndex={-1} className="space-y-2 outline-none">
      {left && (
        <p className="break-words">
          Does not count for the shop: “{left.reason}” <span className="text-muted">({left.by_name ?? "our team"}, {formatWhen(left.at)})</span>
        </p>
      )}
      {left ? (
        <Button variant="outline" className={LONG_LABEL} loading={again.busy} aria-label={`Count it again: order #${code}`} onClick={() => again.run()}>Count it again</Button>
      ) : (
        <ReasonButton label={label} about={`order #${code}`} title={`Leave order #${code} out?`} action="Leave it out" why="Why was it not the shop's fault?" most={500}
          send={(reason) => api.admin.excludeFromScore(id, true, reason)}>
          <p>It does not count in the shop&apos;s figures and its score any more, nor do complaints about it. The stars that the customer gave stay. Do this when it was not the shop&apos;s fault. You can count it again later.</p>
        </ReasonButton>
      )}
      <Refused error={again.error} />
    </div>
  );
}
