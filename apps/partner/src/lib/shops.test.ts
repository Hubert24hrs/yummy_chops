import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, it, vi } from "vitest";

vi.mock("./api", () => ({ useApi: vi.fn() }));
const { ABILITIES, may } = await import("./shops");

it("knows of each role in a shop what the server lets it do", () => {
  const server = readFileSync(resolve(import.meta.dirname, "../../../../services/api/src/gudmeal_api/security/rbac.py"), "utf-8");
  const table = /RESTAURANT_ABILITIES[^{]*\{(.*?)\n\}/s.exec(server)![1]!;
  const theirs = [...table.matchAll(/"(\w+)": frozenset\(\{([^}]*)\}\)/g)].map(([, role, what]) => [role, what!.match(/\w+/g)!.sort()]);
  expect(theirs.map(([role]) => role)).toEqual(["owner", "manager", "staff"]);
  expect(Object.entries(ABILITIES).map(([role, what]) => [role, [...what].sort()])).toEqual(theirs);
});

it("hides nothing from somebody whose role is not known", () => {
  expect(["finance", "menu"].map((what) => may("staff", what))).toEqual([false, false]);
  expect([undefined, "auditor"].map((role) => may(role, "finance"))).toEqual([true, true]);
});
