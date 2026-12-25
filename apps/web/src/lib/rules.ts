import { formatNaira } from "@gudmeal/api-client";
import { safe, serverApi } from "@/lib/server-api";

/** The amounts the help centre and the policies name, as the settings have them now. */
export interface CurrentRules {
  /** How the fees work, with the rates. */
  fees: string | null;
  /** "1.5% of the amount, at least ₦100": what collecting a sender's cash costs. */
  cashCollectionFee: string | null;
  /** The most a rider collects for a sender, per package. */
  cashCollectionMax: string | null;
  /** The most a customer may pay in cash at the door. */
  payOnDeliveryMax: string | null;
  walletTopUp: { min: string; max: string } | null;
  walletMax: string | null;
}

/** Null where the settings can't be read or don't say: the texts then name no amount, never an old one. */
export async function currentRules(): Promise<CurrentRules> {
  const { data } = await safe(serverApi.catalog.publicConfig());
  const part = (key: string) => (data?.[key] ?? {}) as Record<string, unknown>;
  const text = (value: unknown) => (typeof value === "string" && value ? value : null);
  const naira = (value: unknown) => (typeof value === "number" && value > 0 ? formatNaira(value) : null);
  const wallet = part("wallet");
  const [min, max] = [naira(wallet.min_topup_kobo), naira(wallet.max_topup_kobo)];
  return {
    fees: text(data?.fees_text),
    cashCollectionFee: text(part("cash_on_delivery").fee_text),
    cashCollectionMax: naira(part("cash_on_delivery").max_kobo),
    payOnDeliveryMax: naira(part("pay_on_delivery").max_order_kobo),
    walletTopUp: min && max && wallet.topups !== false ? { min, max } : null,
    walletMax: naira(wallet.max_balance_kobo),
  };
}
