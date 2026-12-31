"use client";

import { Select } from "@gudmeal/ui";
import { useState } from "react";

/** A way to sort a list: by what `of` says of a row, the smallest first, or the largest (`down`). */
export interface Way<T> { label: string; of: (row: T) => string | number | null | undefined; down?: boolean }

/** Rows of which nothing is known come last, whichever way it is. */
function inOrder<T>(rows: readonly T[], { of, down = false }: Way<T>): T[] {
  return [...rows].sort((a, b) => {
    const [x, y] = [of(a), of(b)];
    if (x == null || y == null) return Number(x == null) - Number(y == null);
    const by = typeof x === "string" ? x.localeCompare(String(y)) : x - Number(y);
    return down ? -by : by;
  });
}

/** The rows in the chosen order, and the choice. The first way counts at the start, and between rows that are the same. */
export function useSortBy<T>(rows: readonly T[], ways: readonly [Way<T>, ...Way<T>[]]) {
  const [chosen, setChosen] = useState(0);
  return {
    sorted: inOrder(inOrder(rows, ways[0]), ways[chosen] ?? ways[0]),
    sortBy: (
      <label className="flex flex-wrap items-center gap-2 text-sm font-semibold">Sort by
        <span className="w-64 max-w-full font-normal">
          <Select value={chosen} onChange={(e) => setChosen(Number(e.target.value))}>{ways.map((way, i) => <option key={way.label} value={i}>{way.label}</option>)}</Select>
        </span>
      </label>
    ),
  };
}
