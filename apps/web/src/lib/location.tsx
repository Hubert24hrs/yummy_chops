"use client";

import type { GeoPoint, PlaceArea, SavedAddress } from "@gudmeal/api-client";
import { useQuery } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { publicApi } from "./api";
import { useAuth } from "./auth";

export const CITY_NAMES = { lagos: "Lagos", enugu: "Enugu" } as const;

export interface Area {
  name: string;
  city: keyof typeof CITY_NAMES;
  location: GeoPoint;
}

/** A few neighbourhoods (approximate centres), until the server has sent every area we deliver to. */
export const AREAS: Area[] = [
  { name: "Lekki Phase 1", city: "lagos", location: { lat: 6.4478, lng: 3.4723 } },
  { name: "Victoria Island", city: "lagos", location: { lat: 6.4281, lng: 3.4219 } },
  { name: "Ikoyi", city: "lagos", location: { lat: 6.452, lng: 3.435 } },
  { name: "Oniru", city: "lagos", location: { lat: 6.4366, lng: 3.4517 } },
  { name: "Ajah", city: "lagos", location: { lat: 6.4682, lng: 3.5852 } },
  { name: "Yaba", city: "lagos", location: { lat: 6.5095, lng: 3.3711 } },
  { name: "Surulere", city: "lagos", location: { lat: 6.4969, lng: 3.3602 } },
  { name: "Ikeja GRA", city: "lagos", location: { lat: 6.5833, lng: 3.35 } },
  { name: "Gbagada", city: "lagos", location: { lat: 6.555, lng: 3.389 } },
  { name: "Independence Layout", city: "enugu", location: { lat: 6.4473, lng: 7.5214 } },
  { name: "Enugu GRA", city: "enugu", location: { lat: 6.459, lng: 7.505 } },
  { name: "Trans-Ekulu", city: "enugu", location: { lat: 6.484, lng: 7.516 } },
  { name: "New Haven", city: "enugu", location: { lat: 6.44, lng: 7.515 } },
];

/** The saved address things go to now, and whose it is. Its area is the chosen one, its pin says what is near (as in the app). */
interface UsedAddress { uid: string; id: string; location: GeoPoint }

interface LocationState {
  /** The delivery area: chosen by its name, or the one of the address in use. */
  area: Area;
  /** They said where they are: an area was chosen, or an address is in use. Until then `area` is only where the site starts. */
  known: boolean;
  /** Every area we deliver to. */
  areas: Area[];
  setArea: (name: string) => void;
  /** The saved address in use. None when an area was chosen by its name since. */
  usedId: string | null;
  /**
   * Things go to `address` from now on, and the site shows what is near it. False when it is too far from every area we
   * deliver to: then everything stays as it was.
   */
  deliverTo: (address: SavedAddress) => boolean;
  /** After a sign-in: the site shows what is near their first address, unless one of theirs is in use here already. */
  startNear: (saved: SavedAddress[]) => void;
  /** What "near" means now: the pin of the address in use, or else the middle of the chosen area. */
  near: GeoPoint;
}

const AREA_KEY = "gudmeal.area.v2";
const USED_KEY = "gudmeal.used-address.v1";
/** Before 2026-12-30: only the name, of an area that is built in. */
const NAME_KEY = "gudmeal.area.v1";

function read<T>(key: string): Partial<T> {
  try {
    return (JSON.parse(window.localStorage.getItem(key) ?? "null") as Partial<T> | null) ?? {};
  } catch {
    return {}; // storage unavailable, or not in a form this version knows
  }
}

function keep(key: string, value: object | null): void {
  try {
    if (value) window.localStorage.setItem(key, JSON.stringify(value));
    else window.localStorage.removeItem(key);
  } catch {
    /* storage unavailable: it counts while the page is open */
  }
}

/** The server's areas in the cities that this site knows by name. */
const asAreas = (list: Partial<PlaceArea>[]): Area[] =>
  list.flatMap(({ name, city, lat, lng }) =>
    name && (city === "lagos" || city === "enugu") && typeof lat === "number" && typeof lng === "number" ? [{ name, city, location: { lat, lng } }] : []);

function keptArea(): Area | undefined {
  const [area] = asAreas([read<PlaceArea>(AREA_KEY)]);
  if (area) return area;
  try {
    const name = window.localStorage.getItem(NAME_KEY);
    return AREAS.find((a) => a.name === name);
  } catch {
    return undefined;
  }
}

const LocationContext = createContext<LocationState | null>(null);

export function LocationProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const [area, setAreaState] = useState<Area>(AREAS[0]!);
  const [known, setKnown] = useState(false);
  const [used, setUsed] = useState<UsedAddress | null>(null);
  const live = useQuery({ queryKey: ["areas"], queryFn: () => publicApi.catalog.areas(), staleTime: Infinity });
  useEffect(() => {
    const saved = keptArea();
    if (!saved) return;
    setAreaState(saved);
    setKnown(true);
    const { uid, id, location } = read<UsedAddress>(USED_KEY);
    if (uid && id && location) setUsed({ uid, id, location });
  }, []);
  // What the sign-in page has at hand is from before the sign-in.
  const now = useRef({ uid: user?.uid, used });
  useEffect(() => { now.current = { uid: user?.uid, used }; }, [user, used]);
  const areas = useMemo(() => {
    const all = asAreas(live.data ?? []);
    const list = all.length ? all : AREAS;
    return list.some((a) => a.name === area.name) ? list : [area, ...list];
  }, [live.data, area]);
  const value = useMemo<LocationState>(() => {
    const theirs = used && used.uid === user?.uid ? used : null;
    const choose = (next: Area, address: UsedAddress | null) => {
      setAreaState(next);
      setKnown(true);
      setUsed(address);
      keep(AREA_KEY, { name: next.name, city: next.city, ...next.location });
      keep(USED_KEY, address);
    };
    const deliverTo = (address: SavedAddress) => {
      const near = nearestArea(address.location, areas);
      const { uid } = now.current;
      if (near) choose(near, uid ? { uid, id: address.id, location: address.location } : null);
      return near !== null;
    };
    return {
      area,
      known,
      areas,
      setArea: (name) => {
        const found = areas.find((a) => a.name === name);
        if (found) choose(found, null);
      },
      usedId: theirs?.id ?? null,
      deliverTo,
      startNear: ([first]) => {
        const { uid, used } = now.current;
        if (first && used?.uid !== uid) deliverTo(first);
      },
      near: theirs?.location ?? area.location,
    };
  }, [area, known, areas, used, user]);
  return <LocationContext.Provider value={value}>{children}</LocationContext.Provider>;
}

export function useLocation(): LocationState {
  const ctx = useContext(LocationContext);
  if (!ctx) throw new Error("useLocation must be used inside LocationProvider");
  return ctx;
}

/** Distance in km between two points (haversine). */
export function kmBetween(a: GeoPoint, b: GeoPoint): number {
  const rad = (d: number) => (d * Math.PI) / 180;
  const dLat = rad(b.lat - a.lat);
  const dLng = rad(b.lng - a.lng);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(dLng / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.sqrt(h));
}

/** The one of `areas` nearest to `point`, or null when even the nearest is more than `withinKm` away. */
export function nearestArea(point: GeoPoint, areas: Area[], withinKm = 25): Area | null {
  let best: Area | null = null;
  let bestKm = Infinity;
  for (const area of areas) {
    const km = kmBetween(point, area.location);
    if (km < bestKm) {
      bestKm = km;
      best = area;
    }
  }
  return best && bestKm <= withinKm ? best : null;
}

type Here = Pick<LocationState, "area" | "areas" | "usedId">;

/** Whether `address` lies in the area that the shops, times and delivery prices are shown for. */
export const isInArea = (address: { location: GeoPoint }, { area, areas }: Here) => nearestArea(address.location, areas)?.name === area.name;

/**
 * The saved address that an order starts with: the one in use, else one in the chosen area, else the first. The last can be
 * in another part of town: the page has to say so (`isInArea`).
 */
export function addressToStartWith(saved: SavedAddress[] | undefined, here: Here): SavedAddress | undefined {
  return saved?.find((a) => a.id === here.usedId) ?? saved?.find((a) => isInArea(a, here)) ?? saved?.[0];
}
