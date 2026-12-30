import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const replace = vi.fn();
let path = "/";
vi.mock("next/navigation", () => ({ usePathname: () => path, useRouter: () => ({ replace }) }));
let me = { email: "a@yummychops.test", roles: ["customer"], permissions: [] as string[] };
const ask = vi.fn(async () => me);
const emergencies = vi.fn(async () => []);
const alerts = vi.fn(async () => ({ items: [], counts: { normal: 0, high: 0, urgent: 0 } }));
vi.mock("@/lib/api", () => ({ useApi: () => ({ me: { get: ask }, admin: { emergencies, alerts } }) }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: { uid: "u1" }, loading: false, signOut: vi.fn() }) }));

const { default: ConsoleLayout } = await import("./layout");
const { usePageName } = await import("@/lib/title");
const signIn = (role: string, permissions: string[], at = "/", page = <p>the page</p>) => {
  me = { email: `${role}@yummychops.test`, roles: ["customer", role], permissions };
  path = at;
  document.title = "Yummy Chops Command Centre";
  const qc = new QueryClient();
  render(<QueryClientProvider client={qc}><ConsoleLayout>{page}</ConsoleLayout></QueryClientProvider>);
  return qc;
};
const menu = () => screen.queryAllByRole("link").map((a) => a.textContent?.trim()).filter((t) => t && !/yummy/i.test(t));

describe("the Command Centre's menu", () => {
  afterEach(() => { cleanup(); vi.clearAllMocks(); });

  it("shows a hub agent the hubs only, and starts there", async () => {
    signIn("hub_agent", ["hubs:operate"]);
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/hubs"));
    expect(menu()).toEqual(["Hubs"]);
    expect(screen.queryByText("the page")).toBeNull();
    // Nor what the API would not tell them.
    expect(emergencies).not.toHaveBeenCalled();
    expect(alerts).not.toHaveBeenCalled();
  });

  it("shows customer care the orders, customers, refunds and support, on the overview", async () => {
    signIn("support_agent", ["orders:read_all", "refunds:request", "support:manage", "users:read"]);
    await waitFor(() => expect(menu()).toEqual(["Overview", "Orders", "Customers", "Refunds", "Support"]));
    expect(screen.getByRole("link", { name: "Customers" }).getAttribute("href")).toBe("/customers");
    expect(screen.getByText("Customer care")).toBeTruthy();
    expect(screen.getByText("the page")).toBeTruthy();
    expect(replace).not.toHaveBeenCalled();
    await waitFor(() => expect([emergencies.mock.calls.length, alerts.mock.calls.length]).toEqual([1, 1]));
  });

  it("shows finance all about the money, also the checks and the report", async () => {
    signIn("finance_manager", ["orders:read_all", "payments:read", "ledger:read", "payouts:approve"]);
    await waitFor(() => expect(menu()).toEqual(["Overview", "Orders", "Payments", "Finance", "Carrier payouts", "Checks", "Report"]));
    expect(["Carrier payouts", "Checks", "Report"].map((name) => screen.getByRole("link", { name }).getAttribute("href"))).toEqual(["/carriers", "/checks", "/report"]);
    await waitFor(() => expect(alerts).toHaveBeenCalled()); // about refunds and payments
    expect(emergencies).not.toHaveBeenCalled(); // riders in need are for the support team
  });

  it("shows only administrators who is on our team", async () => {
    signIn("super_admin", ["orders:read_all", "users:manage_roles"]);
    expect(await screen.findByText("Administrator")).toBeTruthy(); // their role, in words
    expect(menu()).toEqual(["Overview", "Orders", "Team"]);
    expect(screen.getByRole("link", { name: "Team" }).getAttribute("href")).toBe("/team");
    cleanup();
    signIn("operations_manager", ["orders:read_all", "users:read", "audit:read"]);
    await waitFor(() => expect(menu()).toEqual(["Overview", "Orders", "Customers", "Audit log"]));
  });

  it("opens neither the menu nor a page before it is known what somebody may see", async () => {
    let know: (value: typeof me) => void = () => undefined;
    ask.mockImplementationOnce(() => new Promise((done) => { know = done; }));
    signIn("hub_agent", ["hubs:operate"]);
    expect([menu(), screen.queryByText("the page")]).toEqual([[], null]);
    expect(screen.getAllByRole("button", { name: "Sign out" }).length).toBeGreaterThan(0);
    await act(async () => know(me));
    await waitFor(() => expect(menu()).toEqual(["Hubs"]));
    expect(screen.queryByText("the page")).toBeNull(); // the overview is not for them
  });

  it("opens all of it when that can't be found out, and keeps the page while it asks again", async () => {
    ask.mockRejectedValueOnce(new Error("We couldn't reach Yummy Chops."));
    const qc = signIn("support_agent", ["orders:read_all"]);
    expect(await screen.findByText("the page")).toBeTruthy();
    expect(menu()).toContain("Support");
    let know: (value: typeof me) => void = () => undefined;
    ask.mockImplementationOnce(() => new Promise((done) => { know = done; }));
    await act(async () => void qc.refetchQueries({ queryKey: ["me"] }));
    expect(screen.getByText("the page")).toBeTruthy();
    await act(async () => know(me));
    await waitFor(() => expect(menu()).toEqual(["Overview", "Orders"]));
    expect(screen.getByText("the page")).toBeTruthy();
  });

  it("does not take a hub agent away from the hub's own page", async () => {
    signIn("hub_agent", ["hubs:operate"], "/hubs");
    await waitFor(() => expect(menu()).toEqual(["Hubs"]));
    expect(replace).not.toHaveBeenCalled();
    expect(screen.getByText("the page")).toBeTruthy();
  });

  it("says who can open a page that is not for somebody, instead of the page, and shows the way to theirs", async () => {
    signIn("support_agent", ["orders:read_all", "refunds:request", "support:manage", "users:read"], "/finance");
    expect((await screen.findByRole("alert")).textContent).toBe("Only Finance and administrators can open this page.Go to Overview");
    expect(screen.getByRole("link", { name: "Go to Overview" }).getAttribute("href")).toBe("/");
    expect(screen.queryByText("the page")).toBeNull();
    cleanup();
    signIn("hub_agent", ["hubs:operate"], "/orders/o1"); // a page below one of the menu
    expect((await screen.findByRole("alert")).textContent).toBe("Only Customer care, Operations, Finance and administrators can open this page.Go to Hubs");
    cleanup();
    signIn("operations_manager", ["orders:read_all"], "/team");
    expect((await screen.findByRole("alert")).textContent).toContain("Only administrators can open this page.");
    cleanup();
    signIn("operations_manager", ["orders:read_all"], "/oders"); // no page at all: that is said in its place
    expect(await screen.findByText("the page")).toBeTruthy();
  });

  it("names the page in the browser's tab: a page about one thing by its own name", async () => {
    signIn("operations_manager", ["orders:read_all"], "/orders");
    await waitFor(() => expect(document.title).toBe("Orders · Yummy Chops Command Centre"));
    cleanup();
    const Order = () => { usePageName("Order AB12CD"); return <p>an order</p>; };
    signIn("operations_manager", ["orders:read_all"], "/orders/o1", <Order />);
    await waitFor(() => expect(document.title).toBe("Order AB12CD · Yummy Chops Command Centre"));
    // Next.js adds its own title a moment later: the first one in the page counts.
    document.head.prepend(Object.assign(document.createElement("title"), { textContent: "Yummy Chops Command Centre" }));
    await waitFor(() => expect(document.title).toBe("Order AB12CD · Yummy Chops Command Centre"));
    cleanup();
    expect(document.title).toBe("Yummy Chops Command Centre");
  });

  it("moves to the page that is open on a phone, where the menu is one long line, and moves nothing else", async () => {
    const jump = HTMLElement.prototype.scrollIntoView = vi.fn();
    const width = { offsetLeft: (el: HTMLElement) => (el.getAttribute("href") === "/audit" ? 900 : 0), offsetWidth: () => 100, clientWidth: () => 360 };
    for (const [name, of] of Object.entries(width)) Object.defineProperty(HTMLElement.prototype, name, { configurable: true, get() { return of(this as HTMLElement); } });
    signIn("operations_manager", ["orders:read_all", "users:read", "audit:read"], "/audit");
    await waitFor(() => expect(screen.getByRole("navigation").scrollLeft).toBe(770)); // in the middle of the line
    expect(jump).not.toHaveBeenCalled();
    for (const name of Object.keys(width)) Reflect.deleteProperty(HTMLElement.prototype, name);
    Reflect.deleteProperty(HTMLElement.prototype, "scrollIntoView");
  });

  it("tells an account without a role what to do", async () => {
    signIn("nobody", []);
    expect((await screen.findByRole("alert")).textContent).toContain("no Command Centre permissions");
  });
});
