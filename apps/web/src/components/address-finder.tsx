"use client";

import type { PlaceLookup } from "@gudmeal/api-client";
import { AddressSearch } from "@gudmeal/ui";
import { useApi } from "@/lib/api";
import { useLocation } from "@/lib/location";

/**
 * Finds an exact address by typing it, or with this device's location. Forms that only knew the neighbourhood sent
 * the rider (and priced the trip) to its middle; the list of areas stays for an address the search cannot find.
 */
export function AddressFinder({ onPicked, onTyped, id, label = "Find the exact address" }: {
  onPicked: (found: PlaceLookup) => void; onTyped?: (text: string) => void; id?: string; label?: string;
}) {
  const api = useApi();
  const { area, near, known } = useLocation();
  // Nobody has said where they are: then we search in every city, and no distance is shown from a place they may not know.
  const from = known ? { near, city: area.city } : undefined;
  return (
    <AddressSearch
      id={id}
      label={label}
      search={(q, session) => api.places.suggestions(q, session, from?.near, from?.city).then((r) => r.suggestions)}
      details={(placeId, session) => api.places.details(placeId, session)}
      reverse={(point) => api.places.reverse(point)}
      onPicked={onPicked}
      onTyped={onTyped}
    />
  );
}

/** True when the search found the building or the street, so its text can fill the street field in. */
export const isPrecise = (found: PlaceLookup) => found.place.precision === "rooftop" || found.place.precision === "street";
