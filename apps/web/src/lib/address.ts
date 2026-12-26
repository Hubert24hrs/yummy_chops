import type { DeliveryAddress } from "@gudmeal/api-client";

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

/** A whole address in one line: house, street, estate and area. An address from the search has its area in `line1` already. */
export function addressLine(a: Pick<DeliveryAddress, "line1" | "area" | "estate" | "building">): string {
  const written = a.line1.split(",").map((part) => part.trim().toLowerCase());
  const more = [a.estate, a.area].filter((part) => part && !written.includes(part.trim().toLowerCase()));
  return [a.building, a.line1, ...more].filter(Boolean).join(", ");
}
