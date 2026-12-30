import type { MenuItem } from "@gudmeal/api-client";

/** Whether something on the menu is what somebody looks for: every word they typed is somewhere in it. */
export const has = (item: MenuItem, search: string) => {
  const text = [item.name, item.brand, item.unit_label, item.description].join(" ").toLowerCase();
  return search.toLowerCase().split(/\s+/).every((word) => text.includes(word));
};
