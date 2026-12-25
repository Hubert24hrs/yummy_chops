import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const replace = vi.fn();
let path = "/";
vi.mock("next/navigation", () => ({ usePathname: () => path, useRouter: () => ({ replace }) }));
let me = { email: "a@yummychops.test", roles: ["customer"], permissions: [] as string[] };
vi.mock("@/lib/api", () => ({ useApi: () => ({ me: { get: async () => me }, admin: { emergencies: async () => [] } }) }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: { uid: "u1" }, loading: false, signOut: vi.fn() }) }));

const { default: ConsoleLayout } = await import("./layout");
const signIn = (role: string, permissions: string[], at = "/") => {
  me = { email: `${role}@yummychops.test`, roles: ["customer", role], permissions };
  path = at;
  render(<QueryClientProvider client={new QueryClient()}><ConsoleLayout><p>the page</p></ConsoleLayout></QueryClientProvider>);
};
const menu = () => screen.getAllByRole("link").map((a) => a.textContent?.trim()).filter((t) => t && !/yummy/i.test(t));

describe("the Command Centre's menu", () => {
  afterEach(() => { cleanup(); replace.mockClear(); });

  it("shows a hub agent the hubs only, and starts there", async () => {
    signIn("hub_agent", ["hubs:operate"]);
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/hubs"));
    expect(menu()).toEqual(["Hubs"]);
    expect(screen.queryByText("the page")).toBeNull();
  });

  it("shows customer care the orders, refunds and support, on the overview", async () => {
    signIn("support_agent", ["orders:read_all", "refunds:request", "support:manage", "users:read"]);
    await waitFor(() => expect(menu()).toEqual(["Overview", "Orders", "Refunds", "Support"]));
    expect(screen.getByText("the page")).toBeTruthy();
    expect(replace).not.toHaveBeenCalled();
  });

  it("shows finance what transport companies are owed", async () => {
    signIn("finance_manager", ["orders:read_all", "payments:read", "ledger:read", "payouts:approve"]);
    await waitFor(() => expect(menu()).toEqual(["Overview", "Orders", "Payments", "Finance", "Carrier payouts"]));
    expect(screen.getByRole("link", { name: "Carrier payouts" }).getAttribute("href")).toBe("/carriers");
  });

  it("does not take a hub agent away from the hub's own page", async () => {
    signIn("hub_agent", ["hubs:operate"], "/hubs");
    await waitFor(() => expect(menu()).toEqual(["Hubs"]));
    expect(replace).not.toHaveBeenCalled();
    expect(screen.getByText("the page")).toBeTruthy();
  });

  it("tells an account without a role what to do", async () => {
    signIn("nobody", []);
    expect((await screen.findByRole("alert")).textContent).toContain("no Command Centre permissions");
  });
});
