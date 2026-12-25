/**
 * The business behind Yummy Chops and the rules only its owner can decide, for the customer policies (/terms, /refunds,
 * /delivery). Paystack's merchant terms ask a website that takes payments for the official business name, an address,
 * customer service contacts, and refund and delivery policies.
 *
 * Nothing here is made up: what the owner has not given stays `null`. While anything is null, or the owner has not
 * approved the texts after a lawyer read them (`APPROVED_ON`), the three pages say only that the policies are being
 * finalised and how to reach us (`policiesReady`). The drafts themselves show on a developer's computer
 * (`npm run dev:web`), with every open point marked.
 */
export interface BusinessFacts {
  /** The name customers know. */
  brand: string;
  website: string;
  /** The registered company name, exactly as on the CAC certificate. */
  legalName: string | null;
  /** The CAC registration number (the number after "RC"). */
  rcNumber: string | null;
  /** The registered office address. */
  address: string | null;
  /** The customer care phone number (the API's SUPPORT_PHONE shows it on the Support page). */
  phone: string | null;
  /** The customer care mailbox (Zoho Mail on yummy247.com). */
  email: string;
}

export const BUSINESS: BusinessFacts = {
  brand: "Yummy Chops",
  website: "yummy247.com",
  legalName: null,
  rcNumber: null,
  address: null,
  phone: null,
  email: "customercare@yummy247.com",
};

/** What each missing fact is called where it is missing. */
export const FACT_NAMES = {
  legalName: "registered company name",
  rcNumber: "RC number",
  address: "registered address",
  phone: "customer care phone number",
} as const;

/** The owner's rules, each as the sentence or sentences the policy prints. */
export const DECISIONS: Record<keyof typeof DECISION_NAMES, string | null> = {
  minimumAge: null,
  prohibitedItems: null,
  lostOrDamaged: null,
  liabilityLimit: null,
  courts: null,
  returns: null,
  refundTiming: null,
  failedDelivery: null,
  uncollectedPickup: null,
};

/** What each rule must settle. */
export const DECISION_NAMES = {
  minimumAge: "the minimum age to place orders and pay, and whether younger customers may order with a parent's or guardian's permission",
  prohibitedItems: "the full list of items that cannot be sent, for example cash, weapons, drugs, flammable or hazardous goods and live animals",
  lostOrDamaged: "the time limit for reporting a lost or damaged package, and what Yummy Chops pays for it, up to what amount",
  liabilityLimit: "with a lawyer: any limit on Yummy Chops' liability, for example to the amount paid for the order",
  courts: "with a lawyer: which courts hear disputes, and whether a dispute goes to mediation or arbitration first",
  returns: "whether delivered items can be returned at all (food, medicines and personal care products usually cannot be taken back; sealed, unopened groceries or beauty products might), how, and within how many days",
  refundTiming: "with Paystack: how refunds of card, bank transfer and USSD payments reach the customer, and how long they usually take",
  failedDelivery: "how long a rider waits and how we try to reach the customer, and what happens to the order and the money when nobody was there, the phone was not answered or the address was wrong",
  uncollectedPickup: "how long a shop keeps an order that is not collected, and whether it is refunded",
} as const;

/** The day the policies take effect, as customers read it ("1 February 2027"). */
export const EFFECTIVE_FROM: { date: string | null } = { date: null };

/** The day the owner approved the texts, after a lawyer read them. Null: they are drafts. */
export const APPROVED_ON: { date: string | null } = { date: null };

/** What is still open, in words: empty when the policies can be published. */
export function openPoints(): string[] {
  const missing = (names: Record<string, string>, values: Record<string, unknown>) =>
    Object.entries(names).filter(([key]) => !values[key]).map(([, name]) => name);
  return [
    ...missing(FACT_NAMES, { ...BUSINESS }),
    ...missing(DECISION_NAMES, DECISIONS),
    ...(EFFECTIVE_FROM.date ? [] : ["the date the policies take effect"]),
    ...(APPROVED_ON.date ? [] : ["the owner's approval, after a lawyer has read them"]),
  ];
}

export const policiesReady = (): boolean => openPoints().length === 0;

/** The customer policies, in the order the help centre and the policy pages list them. */
export const POLICIES = [
  { href: "/terms", title: "Terms of Service" },
  { href: "/refunds", title: "Refund and cancellation policy" },
  { href: "/delivery", title: "Delivery policy" },
  { href: "/privacy", title: "Privacy policy" },
] as const;
