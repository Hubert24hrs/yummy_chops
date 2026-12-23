import { formatNaira } from "@gudmeal/api-client";
import { useQuery } from "@tanstack/react-query";
import { publicApi } from "@/lib/api";

/**
 * The most a rider may collect for a sender, as the API publishes it (`cash_on_delivery.max_kobo`: the package
 * limit, or what a rider may carry when that is lower). Null until it is known.
 */
export function useCodLimit(): number | null {
  const config = useQuery({ queryKey: ["public-config"], queryFn: () => publicApi.catalog.publicConfig(), staleTime: 300_000 });
  const max = (config.data?.cash_on_delivery as { max_kobo?: unknown } | undefined)?.max_kobo;
  return typeof max === "number" && max > 0 ? max : null;
}

/** "Up to ₦50,000 per package. " once the limit is known, otherwise nothing. */
export function codLimitText(maxKobo: number | null): string {
  return maxKobo ? `Up to ${formatNaira(maxKobo)} per package. ` : "";
}

/** The form's message when the amount is above the limit, otherwise null. */
export function codAboveLimit(codKobo: number, maxKobo: number | null): string | null {
  return maxKobo && codKobo > maxKobo ? `A rider can collect at most ${formatNaira(maxKobo)} per package` : null;
}
