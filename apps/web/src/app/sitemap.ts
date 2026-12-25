import type { MetadataRoute } from "next";
import { policiesReady } from "@/lib/legal";
import { pharmaciesClosed, safe, serverApi, shopsAreInvented } from "@/lib/server-api";

export const dynamic = "force-dynamic";

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const site = process.env.NEXT_PUBLIC_SITE_URL ?? "http://localhost:3000";
  // Shops are listed once they are known to be real: search engines must not show invented ones as businesses.
  const [{ data }, invented, noPharmacies] = await Promise.all([
    safe(serverApi.catalog.restaurants({ limit: 100, vertical: "all" })), shopsAreInvented(), pharmaciesClosed(),
  ]);
  const shops = invented === false ? (data ?? []) : [];
  const policies = policiesReady() ? ["/terms", "/refunds", "/delivery"] : [];
  const pages = ["", "/food", ...(noPharmacies ? [] : ["/pharmacy"]), "/beauty", "/groceries", "/foodstuff", "/send", "/discover", "/support", "/restaurants", "/assistant", "/partner-with-us", "/ride", "/help", ...policies, "/privacy", "/delete-account"].map((p) => ({
    url: `${site}${p}`, changeFrequency: "daily" as const, priority: p === "" ? 1 : 0.7,
  }));
  return [...pages, ...shops.map((r) => ({ url: `${site}/restaurants/${r.id}`, changeFrequency: "daily" as const, priority: 0.8 }))];
}
