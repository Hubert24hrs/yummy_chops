import { formatNaira } from "@gudmeal/api-client";
import { useQuery } from "@tanstack/react-query";
import { publicApi } from "@/lib/api";

/** What a rider may collect for a sender and what that costs. */
export interface CashCollection {
  /** The most per package (the package limit, or what a rider may carry when that is lower). Null until it is known. */
  maxKobo: number | null;
  /** "1.5% of the amount, at least ₦100"; empty when it is free, null until it is known. */
  feeText: string | null;
}

/** Both as the API publishes them (`cash_on_delivery`), so they follow the settings of the Command Centre. */
export function useCashCollection(): CashCollection {
  const config = useQuery({ queryKey: ["public-config"], queryFn: () => publicApi.catalog.publicConfig(), staleTime: 300_000 });
  const rules = config.data?.cash_on_delivery as { max_kobo?: unknown; fee_text?: unknown } | undefined;
  const max = rules?.max_kobo;
  return {
    maxKobo: typeof max === "number" && max > 0 ? max : null,
    feeText: typeof rules?.fee_text === "string" ? rules.fee_text : null,
  };
}

/** Under the amount field: "Up to ₦50,000 per package. A collection fee (1.5% of the amount, at least ₦100) is added…" */
export function cashCollectionHint({ maxKobo, feeText }: CashCollection): string {
  const limit = maxKobo ? `Up to ${formatNaira(maxKobo)} per package. ` : "";
  if (feeText === "") return limit.trim();
  return `${limit}A collection fee${feeText ? ` (${feeText})` : ""} is added to your booking.`;
}

/** The form's message when the amount is above the limit, otherwise null. */
export function codAboveLimit(codKobo: number, maxKobo: number | null): string | null {
  return maxKobo && codKobo > maxKobo ? `A rider can collect at most ${formatNaira(maxKobo)} per package` : null;
}
