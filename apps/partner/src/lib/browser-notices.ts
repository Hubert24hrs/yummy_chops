"use client";

import { ApiError, type GudMealApi } from "@gudmeal/api-client";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { useAction } from "./action";
import { useApi } from "./api";
import { useAuth } from "./auth";
import { firebaseApp } from "./firebase";

/** Google's address of this browser, as our server has it: kept on this device while the switch is on. */
const ADDRESS = "gudmeal.partner-notices.v1";
const HERE = ["browser-notices"];
/** Nobody waits longer than this to sign out. */
const PATIENCE = 3_000;

function kept(): string | null {
  try {
    return window.localStorage.getItem(ADDRESS);
  } catch {
    return null; // a browser that keeps nothing has not been switched on either
  }
}

/** One step after the other: signing out right after the start must have the last word. */
let last: Promise<unknown> = Promise.resolve();
function inTurn<T>(step: () => Promise<T>): Promise<T> {
  const now = last.then(step);
  last = now.catch(() => undefined);
  return now;
}

/** Our server hears where to reach this browser. It remembers the shops that this person works in at that moment. */
const remember = (api: GudMealApi) => inTurn(async () => {
  const { getMessaging, getToken } = await import("firebase/messaging");
  await navigator.serviceWorker.register("/notices-sw.js");
  const address = await getToken(getMessaging(firebaseApp()), {
    vapidKey: process.env.NEXT_PUBLIC_FIREBASE_VAPID_KEY, serviceWorkerRegistration: await navigator.serviceWorker.ready,
  });
  await api.me.registerDevice(address);
  window.localStorage.setItem(ADDRESS, address);
});

/** Without its worker the browser shows no notices, whatever our server still knows. */
async function stop(): Promise<void> {
  window.localStorage.removeItem(ADDRESS);
  await (await navigator.serviceWorker.getRegistration())?.unregister();
}

const forget = (tell: (address: string) => Promise<unknown>) => inTurn(async () => {
  const address = kept();
  if (!address) return;
  await tell(address);
  await stop();
});

/** "Tell me on this computer when an order comes in". `on` is null while it is not known, and where it can't be: without the
 * key of our Firebase project, or in a browser that has no such notices. */
export function useBrowserNotices() {
  const api = useApi();
  const qc = useQueryClient();
  const here = useQuery({
    queryKey: HERE,
    enabled: !!process.env.NEXT_PUBLIC_FIREBASE_VAPID_KEY,
    staleTime: Infinity,
    queryFn: async () => {
      const { isSupported } = await import("firebase/messaging");
      if (!(await isSupported())) return null;
      if (!kept() || Notification.permission !== "granted") return false;
      // At every start: Google may have given the browser a new address, and this person another shop. If it can't be done
      // now, our server still has what it heard last.
      await remember(api).catch(() => undefined);
      return true;
    },
  });
  const change = useAction({
    mutationFn: async ({ on, asked }: { on: boolean; asked?: Promise<unknown> }) => {
      if (!on) {
        await forget((address) => api.me.forgetDevice(address));
        return false;
      }
      await asked;
      if (Notification.permission !== "granted") {
        throw new Error("Your browser does not let this site show notices. Allow it in the browser's settings for this site, then switch this on again.");
      }
      try {
        await remember(api);
      } catch (error) {
        await stop().catch(() => undefined);
        throw error instanceof ApiError ? error : new Error("We couldn't set up notices in this browser. Check your connection and try again.");
      }
      return true;
    },
    onSuccess: (on) => { qc.setQueryData(HERE, on); },
  });
  const { data: on = null } = here;
  return {
    on: on !== null && change.isPending ? change.variables.on : on,
    // Browsers ask their question only while they still know that somebody pressed something: before anything else is done.
    turn: (to: boolean) => change.run({ on: to, asked: to ? Notification.requestPermission() : undefined }),
    problem: change.error?.message,
  };
}

/** Signing out also forgets this browser: the next person at this computer has nothing to do with these orders. */
export function useSignOut() {
  const api = useApi();
  const { signOut } = useAuth();
  return useAction({
    mutationFn: async () => {
      const enough = new Promise((done) => { setTimeout(done, PATIENCE); });
      const forgotten = forget((address) => Promise.race([api.me.forgetDevice(address).catch(() => undefined), enough]));
      await Promise.race([forgotten.catch(() => undefined), enough]);
      await signOut();
    },
  });
}

/** A session can also end without "Sign out": with a new password, or when a role was taken away. Nobody may tell our server then
 * (it hears from Google that this browser is gone), but whoever sits here now has nothing to do with these orders either. */
export const forgetAfterSession = () => forget(async () => undefined).catch(() => undefined);

/** Somebody pressed a notice while the site was open: the page that it is about opens in this tab (public/notices-sw.js). */
export function useNoticePresses() {
  const router = useRouter();
  useEffect(() => {
    const worker = navigator.serviceWorker as ServiceWorkerContainer | undefined; // not on an address without https
    const go = ({ data }: MessageEvent<{ page?: string } | null>) => { if (data?.page) router.push(data.page); };
    worker?.addEventListener("message", go);
    return () => worker?.removeEventListener("message", go);
  }, [router]);
}
