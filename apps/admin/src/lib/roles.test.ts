import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, it } from "vitest";
import { MAY_OPEN, onlyFor } from "./roles";

it("says of every page who may open it, as the server decides it", () => {
  const rules = readFileSync(resolve(import.meta.dirname, "../../../../services/api/src/gudmeal_api/security/rbac.py"), "utf-8");
  const value = (name: string) => rules.match(new RegExp(`\\b${name} = "([^"]+)"`))![1]!;
  const roles = [...rules.matchAll(/Role\.(\w+): frozenset\(\s*\{([^}]*)\}/g)].map(([, role, may]) => ({ role: value(role!), may: [...may!.matchAll(/P\.(\w+)/g)].map(([, p]) => value(p!)) }));
  expect(roles.map((r) => r.role)).toEqual(expect.arrayContaining(["support_agent", "operations_manager", "finance_manager", "marketing_manager", "hub_agent"]));
  for (const [permission, who] of Object.entries(MAY_OPEN)) {
    expect([permission, [...who].sort()]).toEqual([permission, roles.filter((r) => r.may.includes(permission)).map((r) => r.role).sort()]);
  }
  const menu = readFileSync(resolve(import.meta.dirname, "../app/(console)/layout.tsx"), "utf-8");
  for (const [, permission] of menu.matchAll(/, "(\w+:\w+)"\]/g)) expect(MAY_OPEN).toHaveProperty([permission!]);
  expect(["payments:read", "hubs:operate", "config:read", "users:manage_roles"].map(onlyFor)).toEqual([
    "Only Finance and administrators can open this page.", "Only Operations, Hub and administrators can open this page.",
    "Only Operations, Finance, Marketing and administrators can open this page.", "Only administrators can open this page.",
  ]);
});
