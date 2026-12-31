import { forgetTyped } from "./address";

/**
 * The phone number the rider calls about a delivery. Checkout needs one for delivery orders (the API refuses a
 * delivery order without it), fills it in from the saved address, this browser or the account, and remembers it.
 * The app does the same (`mobile/customer/lib/features/cart/contact_phone.dart`).
 */

export const MISSING_PHONE = "Add a phone number so the rider can call you";
export const INVALID_PHONE = "Enter a Nigerian phone number, like 0803 000 0000 or +234 803 000 0000";

const STORAGE_KEY = "gudmeal.contact-phone.v1";
/** Whose number it is, as in the app. One that was kept without it (before this was added) is anyone's. */
const OWNER_KEY = "gudmeal.contact-phone-of.v1";

/**
 * Accepts 0803 000 0000, 803 000 0000 or +234 803 000 0000 and returns E.164 (+234…), or null. Also 234 803 000 0000
 * without the "+" (as copied from WhatsApp) and +234 (0) 803 000 0000 with the trunk 0 kept.
 */
export function normaliseNigerianPhone(input: string | null | undefined): string | null {
  const digits = (input ?? "").replace(/[^\d+]/g, "").replace(/^\+?2340?(?=[789][01]\d{8}$)/, "+234");
  if (/^\+234[789][01]\d{8}$/.test(digits)) return digits;
  if (/^0[789][01]\d{8}$/.test(digits)) return `+234${digits.slice(1)}`;
  if (/^[789][01]\d{8}$/.test(digits)) return `+234${digits}`;
  return null;
}

/** Why the number cannot be used for a delivery, or null when it can. */
export function phoneProblem(input: string): string | null {
  if (!input.trim()) return MISSING_PHONE;
  return normaliseNigerianPhone(input) ? null : INVALID_PHONE;
}

/**
 * The number that `uid` used at the last checkout in this browser. Null when that was somebody else's: a rider must not
 * call the last customer about the next one's order.
 */
export function rememberedPhone(uid: string | undefined): string | null {
  try {
    const owner = window.localStorage.getItem(OWNER_KEY);
    return owner === null || owner === uid ? window.localStorage.getItem(STORAGE_KEY) : null;
  } catch {
    return null;
  }
}

export function rememberPhone(phone: string, uid: string | undefined): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, phone);
    if (uid) window.localStorage.setItem(OWNER_KEY, uid);
    else window.localStorage.removeItem(OWNER_KEY);
  } catch {
    // private window or blocked storage: the saved address still has it
  }
}

/** With the account that leaves this browser. What it typed at checkout has the number too, and the address with it. */
export function forgetPhone(): void {
  forgetTyped();
  try {
    window.localStorage.removeItem(STORAGE_KEY);
    window.localStorage.removeItem(OWNER_KEY);
  } catch {
    // blocked storage: none was kept
  }
}
