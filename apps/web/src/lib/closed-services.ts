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

const useConfig = (vertical: MerchantVertical) => useQuery({
  queryKey: ["public-config"], queryFn: () => publicApi.catalog.publicConfig(), staleTime: 300_000, enabled: vertical in SWITCH,
}).data;

/** Whether this service is closed for now, so its page says "coming soon" instead of showing an empty list of shops. */
export function useServiceClosed(vertical: MerchantVertical): boolean {
  return isClosed(useConfig(vertical), vertical);
}

/** Whether we know that it is open: until then the menus don't name it, so nothing is there for a moment and gone again. */
export function useServiceOpen(vertical: MerchantVertical): boolean {
  const config = useConfig(vertical);
  return Boolean(config) && !isClosed(config, vertical);
}
