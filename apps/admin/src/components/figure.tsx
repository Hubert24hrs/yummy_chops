import { Stat } from "@gudmeal/ui";
import type { ComponentProps, ReactNode } from "react";
import { howLong } from "@/components/alerts";

/** A figure with its name. While there is nothing to count it from, the server sends null: that is not zero, and says so. */
export function Figure({ value, ...rest }: Omit<ComponentProps<typeof Stat>, "value"> & { value: string | number | null | undefined }) {
  return <Stat {...rest} value={value ?? <span className="font-sans text-base font-semibold text-muted">No data yet</span>} />;
}

/** The same in a row of a list, where there is no room for words. */
export const orDash = (value: ReactNode): ReactNode => value ?? <span className="text-muted">—</span>;

/** How often each of these things happened. */
export function FigureRows({ rows, none }: { rows: [what: string, times: number][]; none: string }) {
  if (rows.length === 0) return <p className="text-muted">{none}</p>;
  return (
    <dl className="space-y-1">
      {rows.map(([what, times]) => <div key={what} className="flex justify-between gap-3"><dt className="min-w-0 break-words">{what}</dt><dd className="tabular-nums">{times}</dd></div>)}
    </dl>
  );
}

/** 0.873 → "87%". */
export const percent = (share: number | null | undefined): string | null => (share == null ? null : `${Math.round(share * 100)}%`);

/** 4.4 → "4 min"; the server's figures are minutes with a fraction. */
export const minutes = (number: number | null | undefined): string | null => (number == null ? null : number < 1 ? "Under 1 min" : howLong(Math.round(number)));
