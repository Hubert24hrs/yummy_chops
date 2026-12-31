import type { DeliveryAddress, Fulfillment, GeoPoint, PlaceLookup } from "@gudmeal/api-client";
import type { Area } from "./location";

/** What helps the rider from the street to the door. All of it can be left out. */
export interface Door { estate: string; building: string; gate: string }

export const NO_DOOR: Door = { estate: "", building: "", gate: "" };

/** For the fields of a form. */
export function doorOf(a: Partial<DeliveryAddress> | null | undefined): Door {
  return { estate: a?.estate ?? "", building: a?.building ?? "", gate: a?.gate ?? "" };
}

/** For the server: nothing typed is nothing. */
export function doorFields(door: Door): Pick<DeliveryAddress, "estate" | "building" | "gate"> {
  return { estate: door.estate.trim() || null, building: door.building.trim() || null, gate: door.gate.trim() || null };
}

/** The one Account shows first: checkout fills it in, and the shops we show are the ones near it. */
export const isHome = (a: Pick<DeliveryAddress, "label">) => a.label?.trim().toLowerCase() === "home";

/**
 * What somebody typed or chose at checkout and has not paid for yet. It is kept as long as the tab is open: the cart, a shop
 * and the payment page are a step away, and on the way back the order must not go to another house.
 */
export interface Typed {
  wanted: Fulfillment;
  /** The time of an order for later, as the field has it. */
  at: string | null;
  /** The saved address that was chosen by hand, or "new". */
  choice: string | null;
  /** The area that was chosen on the site when the address was typed or chosen. */
  choseIn: string | null;
  line1: string;
  /** Where the street is, also when another area is chosen since. */
  area: Area | null;
  picked: PlaceLookup | null;
  pin: GeoPoint | null;
  door: Door;
  /** Null, also for the number: nobody typed it. */
  notes: string | null;
  /** The saved address that these directions lead to. */
  notesFor: string | null;
  phone: string | null;
  allergies: string;
  /** The new address as text, once it is saved: paying again does not save it twice. */
  savedAs: string | null;
}

const TYPED_KEY = "gudmeal.checkout.typed.v1";

/** What `uid` typed. Nothing of somebody else's: a rider must not go to the last customer's house. */
export function typedBefore(uid: string | undefined): Partial<Typed> {
  try {
    const { uid: theirs, ...typed } = JSON.parse(window.sessionStorage.getItem(TYPED_KEY) ?? "{}") as Partial<Typed> & { uid?: string };
    return uid && theirs === uid ? typed : {};
  } catch {
    return {}; // storage unavailable or unreadable
  }
}

export function keepTyped(uid: string | undefined, typed: Typed): void {
  if (!uid) return;
  try {
    window.sessionStorage.setItem(TYPED_KEY, JSON.stringify({ ...typed, uid }));
  } catch {
    // storage unavailable: it is there while the page is open
  }
}

/**
 * They have said since where things go (the answer to "Where should we deliver?"): the next order goes there, and not to the
 * house they typed before. What else they typed stays.
 */
export function forgetTypedAddress(): void {
  try {
    const typed = JSON.parse(window.sessionStorage.getItem(TYPED_KEY) ?? "null") as (Typed & { uid: string }) | null;
    if (!typed) return;
    const { uid, wanted, at, phone, allergies } = typed;
    window.sessionStorage.setItem(TYPED_KEY, JSON.stringify({ uid, wanted, at, phone, allergies }));
  } catch {
    // storage unavailable or unreadable: nothing is read from it either
  }
}

/** Once it is ordered and paid for, and with the account that leaves this browser. */
export function forgetTyped(): void {
  try {
    window.sessionStorage.removeItem(TYPED_KEY);
  } catch {
    // storage unavailable: nothing was kept
  }
}

/** A whole address in one line: house, street, estate and area. An address from the search has its area in `line1` already. */
export function addressLine(a: Pick<DeliveryAddress, "line1" | "area" | "estate" | "building">): string {
  const written = a.line1.split(",").map((part) => part.trim().toLowerCase());
  const more = [a.estate, a.area].filter((part) => part && !written.includes(part.trim().toLowerCase()));
  return [a.building, a.line1, ...more].filter(Boolean).join(", ");
}
