import { useQuery } from "@tanstack/react-query";
import { publicApi } from "@/lib/api";

/** What the website says while no interstate route can be booked (every hub or carrier is still sample data). */
export const INTERSTATE_COMING_SOON =
  "Interstate waybills are coming soon: we're still signing up the hubs and carriers between cities.";

/**
 * Whether interstate waybills can be booked, as the API publishes it (`waybills.bookable`). Null until it is known,
 * and from a server that does not say (it could book every route it listed): the forms then show as before.
 */
export function useInterstateOpen(): boolean | null {
  const config = useQuery({ queryKey: ["public-config"], queryFn: () => publicApi.catalog.publicConfig(), staleTime: 300_000 });
  const open = (config.data?.waybills as { bookable?: unknown } | undefined)?.bookable;
  return typeof open === "boolean" ? open : null;
}
