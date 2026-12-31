import { formatDayLabel, lagosDay, type CustomerPage, type CustomerRow } from "@gudmeal/api-client";

/** What was looked for last, and who was found. It is kept in the memory of this browser tab only, for "back" from a
 * customer's page: until somebody else signs in, or nobody has looked at it for a few minutes. */
export const FOUND = ["customers-found"];
export interface Found { q: string; rows: CustomerRow[] }

/** "25 Dec 2026", in Lagos. */
export const day = (iso: string): string => { const d = lagosDay(new Date(iso)); return `${formatDayLabel(d)} ${d.slice(0, 4)}`; };

type Who = Omit<CustomerRow, "uid" | "blocked">;
const nothingKnown = ({ name, phone, email, since }: Who) => !name && !phone && !email && !since;
/** Whether nothing is left of somebody but their block: it outlives the account it was set on. */
export const isGone = (customer: Who, blocked: boolean): boolean => blocked && nothingKnown(customer);
/** Whether not even that is left: the answer to lifting such a block. The server doesn't know them from then on. */
export const isNobody = ({ customer, blocked, orders }: CustomerPage): boolean => !blocked && orders.length === 0 && nothingKnown(customer);
