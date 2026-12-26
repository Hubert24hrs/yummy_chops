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
