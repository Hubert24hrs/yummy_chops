/** "1 refund", "2 refunds". */
export const count = (n: number, one: string, many = `${one}s`): string => `${n} ${n === 1 ? one : many}`;

/** An order as everybody else calls it too. An older server sends no code: then a piece of its id. */
export const orderName = (code: string | null | undefined, id: string): string => `Order ${code ? `#${code}` : id.slice(0, 8)}`;

/** How an order came in. */
export const CHANNEL: Record<string, string> = { web: "Website", app: "App", ai_agent: "Yummy", whatsapp: "WhatsApp", phone: "Phone", admin: "Our team" };

/** The accounts of the books, as people call them. What we earn and what we spend has the words of the report (`IN_WORDS` in the
 * API's services/reports.py). */
const ACCOUNTS: Record<string, string> = {
  "cash:paystack": "Our money at Paystack", "cash:flutterwave": "Our money at Flutterwave", "cash:local_sandbox": "Test money (no real payments)", "cash:bank": "Our bank account",
  "liability:customer_funds": "Customers' money, until their order is over", "liability:vat": "VAT that we owe",
  "revenue:commission": "Commission from shops", "revenue:service_fee": "Service fees", "revenue:delivery": "Delivery, after the riders' pay",
  "revenue:plus": "Yummy Chops Plus", "revenue:waybill": "Waybills",
  "expense:refunds": "Refunds we bear", "expense:promotions": "Vouchers and offers we pay for",
  "expense:compensation": "Shops, riders and carriers paid for orders that ended early", "expense:delivery_subsidy": "Delivery that cost more than it brought",
  "expense:provider_fees": "The payment provider's fees", "expense:linehaul": "Transport between cities", "expense:waybill_riders": "Riders of waybills",
};
/** What we owe one shop, rider or carrier: its id comes after the name. */
const OWED: Record<string, string> = { restaurant: "Owed to the shop", rider: "Owed to the rider", carrier: "Owed to the carrier" };

/** An account in words: "Owed to the shop demo-kitchen". One that this page does not know keeps its own name. */
export function accountName(account: string): string {
  const [kind, whom = "", ...id] = account.split(":");
  return ACCOUNTS[account] ?? (kind === "liability" && OWED[whom] && id.length ? `${OWED[whom]} ${id.join(":")}` : account);
}
