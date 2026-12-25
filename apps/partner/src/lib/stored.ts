import { useEffect, useState } from "react";

/** A value this device keeps: it is still there when the page is opened again. */
export function useStored<T>(key: string, initial: T) {
  const [value, setValue] = useState<T>(() => {
    try {
      return (JSON.parse(window.localStorage.getItem(key) ?? "null") as T | null) ?? initial;
    } catch {
      return initial;
    }
  });
  useEffect(() => {
    try {
      window.localStorage.setItem(key, JSON.stringify(value));
    } catch { /* a private window: kept until the page is closed */ }
  }, [key, value]);
  return [value, setValue] as const;
}
