import type { StaffRole } from "@gudmeal/api-client";

/** The roles of our team, and what each may do (`ROLE_PERMISSIONS` in the API's security/rbac.py). */
export const STAFF_ROLES: Record<StaffRole, { label: string; may: string }> = {
  support_agent: { label: "Customer care", may: "Answers requests and alerts, sees all orders and customers, and asks for refunds." },
  operations_manager: {
    label: "Operations",
    may: "Does all that customer care does, steps into orders, sends riders, checks new shops and riders, and can stop a shop, a rider or a customer. Also works at the hubs.",
  },
  finance_manager: { label: "Finance", may: "Decides about refunds, payments and payouts, and sees the books and all orders." },
  marketing_manager: { label: "Marketing", may: "Makes promo codes, and sees the growth figures and the settings." },
  hub_agent: { label: "Hub", may: "Takes in, sends on and hands over packages at a hub. Sees nothing else." },
  super_admin: { label: "Administrator", may: "May do everything: also change prices and settings, and say who is on our team." },
};

export const isStaffRole = (role: string): role is StaffRole => role in STAFF_ROLES;

/** "Operations, Finance". */
export const roleNames = (roles: readonly string[]): string => roles.filter(isStaffRole).map((role) => STAFF_ROLES[role].label).join(", ");

/** Who may open a page, by the permission that it needs (the same file). Administrators may open every one. */
export const MAY_OPEN: Record<string, StaffRole[]> = {
  "orders:read_all": ["support_agent", "operations_manager", "finance_manager"], "refunds:request": ["support_agent", "operations_manager", "finance_manager"],
  "support:manage": ["support_agent", "operations_manager"], "users:read": ["support_agent", "operations_manager"],
  "applications:review": ["operations_manager"], "restaurants:manage": ["operations_manager"], "riders:manage": ["operations_manager"], "ai:monitor": ["operations_manager"],
  "hubs:operate": ["operations_manager", "hub_agent"],
  "payments:read": ["finance_manager"], "ledger:read": ["finance_manager"], "payouts:approve": ["finance_manager"],
  "analytics:read": ["operations_manager", "finance_manager", "marketing_manager"], "config:read": ["operations_manager", "finance_manager", "marketing_manager"],
  "audit:read": ["operations_manager", "finance_manager"], "users:manage_roles": [],
};

/** "Only Finance and administrators can open this page." */
export function onlyFor(permission: string): string {
  const who = [...(MAY_OPEN[permission] ?? []).map((role) => STAFF_ROLES[role].label), "administrators"];
  return `Only ${who.join(", ").replace(/, (\w+)$/, " and $1")} can open this page.`;
}
