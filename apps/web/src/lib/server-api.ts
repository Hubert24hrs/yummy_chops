import "server-only";
import { createApi } from "@gudmeal/api-client";

/** Server-side client for SEO pages (public catalog only — no user tokens on the server). */
export const serverApi = createApi({
  baseUrl: process.env.API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000",
});

/** Whether the server's shops are the invented ones of the test server (`demo_shops`); null: it did not answer. */
export async function shopsAreInvented(): Promise<boolean | null> {
  const { data } = await safe(serverApi.catalog.publicConfig());
  return data && data.demo_shops === true;
}

/** Whether the team has closed the pharmacies for now (Command Centre → Config): until Yummy Chops has its licence. */
export async function pharmaciesClosed(): Promise<boolean> {
  const { data } = await safe(serverApi.catalog.publicConfig());
  return (data?.features as Record<string, unknown> | undefined)?.pharmacies === false;
}

export async function safe<T>(promise: Promise<T>): Promise<{ data: T | null; error: string | null }> {
  try {
    return { data: await promise, error: null };
  } catch (err) {
    return { data: null, error: err instanceof Error ? err.message : "Unavailable" };
  }
}
