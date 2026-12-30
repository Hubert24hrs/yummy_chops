"use client";

import { createAgentsApi, createApi } from "@gudmeal/api-client";
import { useMemo } from "react";
import { useAuth } from "./auth";
import { appCheckToken } from "./firebase";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
export const AGENTS_URL = process.env.NEXT_PUBLIC_AGENTS_URL ?? "http://localhost:8100";

/** Public (unauthenticated) client for browsing. */
export const publicApi = createApi({ baseUrl: API_URL });

/**
 * `fetch` that renews the sign-in when the server refuses it (401), and asks once more with the new one: the same request
 * with the same key, so that nothing can happen twice. When there is no new one, the first answer counts.
 */
export function renewingFetch(renewToken: (() => Promise<string | null>) | undefined): typeof fetch {
  return async (input, init) => {
    const first = await fetch(input, init);
    const headers = init?.headers as Record<string, string> | undefined; // the shared client's own
    if (first.status !== 401 || !headers?.Authorization || !renewToken) return first;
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
