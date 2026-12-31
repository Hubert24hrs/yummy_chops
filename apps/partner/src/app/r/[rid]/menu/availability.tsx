"use client";

import { formatWhen, type MenuItem } from "@gudmeal/api-client";
import { Select, cn } from "@gudmeal/ui";
import { useQueryClient } from "@tanstack/react-query";
import { useAction } from "@/lib/action";
import type { shopWords } from "@/lib/words";

type State = "available" | "today" | "changed";

/** Whether customers can order an item, or one choice of an option: yes, tomorrow again, or when the shop says so. */
export function Availability({ rid, name, words, of, save }: {
  rid: string; name: string; words: ReturnType<typeof shopWords>; of: Pick<MenuItem, "is_available" | "sold_out_until">;
  save: (available: boolean, until?: "changed" | "today") => Promise<unknown>;
}) {
  const qc = useQueryClient();
  const change = useAction({
    mutationFn: (to: State) => (to === "available" ? save(true) : save(false, to)),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["menu", rid] }),
  });
  const now: State = of.is_available ? "available" : of.sold_out_until ? "today" : "changed";
  const shown = (change.isPending && change.variables) || now;
  return (
    <div className="w-full sm:w-64">
      <Select aria-label={`${name}: ${words.available} or ${words.soldOut.toLowerCase()}`} value={shown} disabled={change.isPending}
        className={cn(shown !== "available" && "border-warning font-semibold")} onChange={(e) => change.run(e.target.value as State)}>
        <option value="available">{words.available}</option>
        <option value="today">{words.soldOut} today</option>
        <option value="changed">{words.soldOut} until I change it</option>
      </Select>
      {shown === "today" && of.sold_out_until && <p className="mt-1 text-xs text-muted">Back by itself: {formatWhen(of.sold_out_until)}</p>}
      {change.error && <p role="alert" className="mt-1 text-sm text-danger">{change.error.message}</p>}
    </div>
  );
}
