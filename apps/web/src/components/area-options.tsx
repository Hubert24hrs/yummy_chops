"use client";

import { CITY_NAMES, useLocation } from "@/lib/location";

/** Every area we deliver to, by city and in the order of the alphabet: the options of a `<select>`. */
export function AreaOptions() {
  const { areas } = useLocation();
  return (["lagos", "enugu"] as const).map((city) => (
    <optgroup key={city} label={CITY_NAMES[city]}>
      {areas.filter((a) => a.city === city).sort((a, b) => a.name.localeCompare(b.name)).map((a) => <option key={a.name} value={a.name}>{a.name}</option>)}
    </optgroup>
  ));
}
