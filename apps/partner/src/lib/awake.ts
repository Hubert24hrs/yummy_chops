import { useEffect, useState } from "react";

/** Keeps the screen on while `on` and this page is in sight: a tablet that goes dark after some minutes stops the page, and
 * nothing rings any more. Whether the browser does it: an older one can't, and one that saves its battery refuses. */
export function useAwake(on: boolean): boolean {
  const [awake, setAwake] = useState(false);
  useEffect(() => {
    if (!on || !("wakeLock" in navigator)) return;
    let lock: WakeLockSentinel | null = null;
    let asking = false;
    let over = false;
    const hold = async () => {
      if (over || asking || document.visibilityState !== "visible" || (lock && !lock.released)) return;
      asking = true;
      try {
        lock = await navigator.wakeLock.request("screen");
        lock.addEventListener("release", () => setAwake(false)); // behind another tab, for example
        if (over) await lock.release();
        else setAwake(!lock.released);
      } catch { /* the page then asks to keep the screen on */ } finally {
        asking = false;
      }
    };
    void hold();
    document.addEventListener("visibilitychange", hold);
    return () => {
      over = true;
      document.removeEventListener("visibilitychange", hold);
      void lock?.release().catch(() => undefined);
    };
  }, [on]);
  return awake;
}
