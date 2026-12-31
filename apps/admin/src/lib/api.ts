"use client";

import { createAgentsApi, createApi } from "@gudmeal/api-client";
import { useMemo } from "react";
import { useAuth } from "./auth";
import { appCheckToken } from "./firebase";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
export const AGENTS_URL = process.env.NEXT_PUBLIC_AGENTS_URL ?? "http://localhost:8100";

/**
 * `fetch` that renews the sign-in when the server refuses it (401), and asks once more with the new one: the same request
 * with the same key, so that nothing can happen twice. When there is no new one, the first answer counts, and an ended
 * sign-in leads to the sign-in page. Without this a page left open would say "Trying again" for up to an hour, and no
 * alert could ring. The customers' and the shops' sites do the same.
 */
export function renewingFetch(renewToken: () => Promise<string | null>): typeof fetch {
  return async (input, init) => {
    const first = await fetch(input, init);
    const headers = init?.headers as Record<string, string> | undefined; // the shared client's own
    if (first.status !== 401 || !headers?.Authorization) return first;
    const token = await renewToken().catch(() => null); // without a connection the sign-in may well be fine
    if (!token || headers.Authorization === `Bearer ${token}`) return first;
    return fetch(input, { ...init, headers: { ...headers, Authorization: `Bearer ${token}` } });
  };
}

export function useApi() {
  const { getToken, renewToken } = useAuth();
  return useMemo(
    () => createApi({ baseUrl: API_URL, getToken, getAppCheckToken: appCheckToken, fetchImpl: renewingFetch(renewToken) }),
    [getToken, renewToken],
  );
}

export function useAgentsApi() {
  const { getToken, renewToken } = useAuth();
  return useMemo(
    () => createAgentsApi({ baseUrl: AGENTS_URL, getToken, getAppCheckToken: appCheckToken, fetchImpl: renewingFetch(renewToken) }),
    [getToken, renewToken],
  );
}
