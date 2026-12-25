import type { MerchantVertical } from "@gudmeal/api-client";
import { useQuery } from "@tanstack/react-query";
import { publicApi } from "@/lib/api";

/** The settings' name for a service the team can close (Command Centre → Config). Only pharmacies need a licence. */
const SWITCH: Partial<Record<MerchantVertical, string>> = { pharmacy: "pharmacies" };

/** Whether `/v1/config/public` says this service is closed. Open while it does not say. */
export function isClosed(config: Record<string, unknown> | null | undefined, vertical: MerchantVertical): boolean {
  const key = SWITCH[vertical];
  return Boolean(key) && (config?.features as Record<string, unknown> | undefined)?.[key!] === false;
}

/** Whether this service is closed for now, so its page says "coming soon" instead of showing an empty list of shops. */
export function useServiceClosed(vertical: MerchantVertical): boolean {
  const config = useQuery({
    queryKey: ["public-config"], queryFn: () => publicApi.catalog.publicConfig(), staleTime: 300_000, enabled: vertical in SWITCH,
  });
  return isClosed(config.data, vertical);
}
