import { ApiError, type AuditEvent } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

const REASON = "Two customers got cold food on 24 December, and the shop did not pick up the phone.\nThe owner promised to call back on Monday.";
const event = (id: string, over: Partial<AuditEvent> = {}): AuditEvent => ({
  id, occurred_at: "2026-12-24T12:00:00Z", actor_id: "bola", actor_roles: ["operations_manager"], action: "restaurant.status_changed", resource_type: "restaurant",
  resource_id: "shop-1", details: { status: "suspended", reason: REASON }, ...over,
});
const audit = vi.fn(async (_asked: Record<string, unknown>): Promise<AuditEvent[]> => [event("e1")]);
const team = vi.fn(async () => [{ uid: "bola", name: "Bola Ade", email: "bola@example.com" }, { uid: "ada", name: null, email: "ada@example.com" }]);
const supportPeople = vi.fn(async () => [{ uid: "bola", name: "Bola A." }]);
let permissions: string[];
const me = { get: async () => ({ uid: "me-1", roles: [], permissions }) };
vi.mock("next/link", () => ({ default: ({ href, children, ...rest }: { href: string; children: ReactNode }) => <a href={href} {...rest}>{children}</a> }));
vi.mock("@/lib/api", () => ({ useApi: () => ({ me, admin: { audit, team, supportPeople } }) }));

const { default: AuditPage } = await import("./page");
const ADMIN = ["audit:read", "orders:read_all", "users:read", "restaurants:manage", "riders:manage", "support:manage", "users:manage_roles"];
/** The page, once it is known who looks at it. */
async function show(may: string[] = ADMIN) {
  permissions = may;
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><AuditPage /></QueryClientProvider>);
  await waitFor(() => expect(qc.getQueryData(["me"])).toBeTruthy());
  await act(async () => { await new Promise((done) => setTimeout(done)); });
  return qc;
}
// Not by their roles: among hundreds of records that takes jsdom longer than a test may.
const rows = () => [...document.querySelectorAll<HTMLElement>("tbody tr")];
const summary = () => document.querySelector('[role="status"]')!.textContent;
const button = (name: string) => screen.getByRole<HTMLButtonElement>("button", { name });
const set = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const asked = () => audit.mock.calls.at(-1)![0];
const NOTHING = { actor_id: "", resource_type: "", resource_id: "", since: "", until: "", limit: 500 };

beforeEach(() => { audit.mockReset(); }); // back to one record
afterEach(() => { cleanup(); vi.useRealTimers(); vi.clearAllMocks(); });

describe("the audit log", () => {
  it("says who did what and when, with the whole reason", async () => {
    await show();
    await waitFor(() => expect(rows()).toHaveLength(1));
    const row = within(rows()[0]!);
    expect(asked()).toEqual(NOTHING);
    expect(row.getByText("24 Dec 2026, 1:00 PM")).toBeTruthy(); // in Lagos
    expect(row.getByText("Shop: status changed")).toBeTruthy();
    expect([row.getByText("Bola Ade"), row.getByText("Operations")].length).toBe(2);
    const [first, second] = row.getAllByRole("definition");
    expect(first!.textContent).toBe(REASON); // the reason first, and nothing is cut off
    expect(first!.className).toContain("whitespace-pre-wrap");
    expect(second!.textContent).toBe("suspended");
    expect(row.getByRole("link", { name: "shop-1" }).getAttribute("href")).toBe("/restaurants/shop-1");
  });

  it("writes amounts, rates, yes and no, roles and lists in words", async () => {
    const details = {
      amount_kobo: 550_000, auto_approved: false, reason_code: "customer_unavailable", liability: "restaurant", note: null, from_bps: null, to_bps: 1250, count: 0,
      roles: ["finance_manager", "hub_agent"], ends_at: "2026-12-31T23:30:00Z", assigned_to: "bola", account_last4: "0042",
      skipped: [{ tracking_code: "YCW22222222", reason: "Not found" }, { tracking_code: "YCW33333333", reason: "Delivered" }], departed: [],
    };
    audit.mockResolvedValueOnce([event("e1", { action: "refund.requested", resource_type: "order", resource_id: "o1", details: { ...details, code: "YC-12" } })]);
    await show();
    await screen.findByText("Order: refund requested");
    const said = screen.getAllByRole("term").map((term) => `${term.textContent}${term.nextSibling!.textContent}`);
    expect(said).toEqual([
      "Amount: ₦5,500", "Approved by itself: no", "Reason code: customer unavailable", "Who bears it: shop", "From: the same as for every shop", "To: 12.5%", "Count: 0",
      "Roles: Finance, Hub", "Ends at: 1 Jan 2027, 12:30 AM", "Assigned to: Bola Ade", "Account ending: 0042",
      "Skipped: tracking code YCW22222222, reason Not found; tracking code YCW33333333, reason Delivered",
    ]);
    expect(screen.getByRole("link", { name: "YC-12" }).getAttribute("href")).toBe("/orders/o1"); // the order by its code
  });

  it("keeps whole settings closed until somebody wants to read them", async () => {
    audit.mockResolvedValueOnce([event("e1", {
      action: "config.operations_published", resource_type: "config", resource_id: "operations", details: { from_version: 3, to_version: 4, config: { shops: { accept_minutes: 7 } } },
    })]);
    await show();
    expect(await screen.findByText("Settings: times and rules changed")).toBeTruthy();
    const long = screen.getByText("Show all of it").closest("details")!;
    expect(long.open).toBe(false);
    expect(long.textContent).toContain('"accept_minutes": 7');
    expect(screen.getAllByRole("definition").map((line) => line.textContent)).toEqual(["3", "4"]);
  });

  it("shows what one person did, and everything about one thing", async () => {
    audit.mockImplementation(async (want) => (want.actor_id === "ada" ? [event("e2", { actor_id: "ada" })] : [event("e1"), event("e2", { actor_id: "ada" })]));
    await show();
    await waitFor(() => expect(rows()).toHaveLength(2));
    expect(within(screen.getByLabelText("Who did it")).getAllByRole("option").map((o) => o.textContent)).toEqual(["Everybody", "You", "Bola Ade", "ada@example.com", "The platform itself"]);
    set("Who did it", "ada");
    await waitFor(() => expect(rows()).toHaveLength(1));
    expect(asked()).toEqual({ ...NOTHING, actor_id: "ada" });
    expect(screen.queryByRole("button", { name: /^Only this person/ })).toBeNull(); // it is that already
    set("From", "2026-12-24");
    await waitFor(() => expect([asked().since, rows().length]).toEqual(["2026-12-23T23:00:00.000Z", 1]));
    fireEvent.click(button("Everything about this: Shop shop-1"));
    await waitFor(() => expect(asked()).toEqual({ ...NOTHING, resource_type: "restaurant", resource_id: "shop-1" }));
    expect(document.activeElement).toBe(screen.getByRole("status")); // the new list, from its beginning
    expect(["From", "Only one order, person or shop"].map((label) => screen.getByLabelText<HTMLInputElement>(label).value)).toEqual(["", "shop-1"]);
    await waitFor(() => expect(rows()).toHaveLength(2));
    fireEvent.click(button("Only this person: Bola Ade"));
    await waitFor(() => expect(asked()).toEqual({ ...NOTHING, actor_id: "bola", resource_type: "restaurant", resource_id: "shop-1" }));
    fireEvent.click(button("Show everything"));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Show everything" })).toBeNull());
  });

  it("finds a kind of thing, and one thing by its id when that is asked for", async () => {
    await show();
    await waitFor(() => expect(rows()).toHaveLength(1));
    set("What it was about", "refund");
    await waitFor(() => expect(asked()).toEqual({ ...NOTHING, resource_type: "refund" }));
    const since = "2026-11-30T23:00:00.000Z";
    set("Only one order, person or shop", " refund-7 ");
    set("From", "2026-12-01"); // what is typed there stays
    await waitFor(() => expect(asked()).toEqual({ ...NOTHING, resource_type: "refund", since })); // not for the id while somebody types it
    fireEvent.click(button("Find"));
    await waitFor(() => expect(asked()).toEqual({ ...NOTHING, resource_type: "refund", resource_id: "refund-7", since }));
    set("What it was about", "order"); // the id was that of a refund
    await waitFor(() => expect(asked()).toEqual({ ...NOTHING, resource_type: "order", since }));
    expect(screen.getByLabelText<HTMLInputElement>("Only one order, person or shop").value).toBe("");
  });

  it("asks the server for the days that were chosen, as days in Lagos and however long ago", async () => {
    audit.mockImplementation(async (want) => (want.until === "2026-01-02T23:00:00.000Z" ? [] : [event("e1"), event("e2")]));
    await show();
    await waitFor(() => expect(summary()).toBe("2 records."));
    set("From", "0002-01-02"); // the year is still being typed
    set("From", "20260-01-02"); // or got a digit too many
    expect([audit.mock.calls.length, rows().length]).toEqual([1, 2]);
    set("From", "2026-01-02");
    await waitFor(() => expect(asked()).toEqual({ ...NOTHING, since: "2026-01-01T23:00:00.000Z" }));
    set("To", "2026-01-02"); // one whole day
    expect(await screen.findByText("No record like this")).toBeTruthy();
    expect(asked()).toEqual({ ...NOTHING, since: "2026-01-01T23:00:00.000Z", until: "2026-01-02T23:00:00.000Z" });
    set("To", "2026-01-01");
    expect(screen.getByRole("alert").textContent).toBe("This day comes before the first one");
    expect([rows().length, screen.queryByText("No record like this"), summary()]).toEqual([0, null, ""]);
    set("From", "");
    await waitFor(() => expect(asked()).toEqual({ ...NOTHING, until: "2026-01-01T23:00:00.000Z" }));
    expect(audit).toHaveBeenCalledTimes(4); // and never for days that end before they begin
  });

  it("says how far back the records go when there are more of them than come at once", async () => {
    const hour = (n: number) => new Date(Date.parse("2026-12-26T11:00:00Z") - n * 36e5).toISOString();
    audit.mockImplementation(async (want) => (want.actor_id ? [event("e1")] : Array.from({ length: 500 }, (_, n) => event(`e${n}`, { occurred_at: hour(n) }))));
    await show();
    await waitFor(() => expect(rows()).toHaveLength(100));
    const back = "They go back to 5 Dec 2026, 5:00 PM. To see older ones, choose";
    expect(summary()).toBe(`500 records. Only the newest 500 can be shown at once. ${back} the days, a person or what it was about.`);
    fireEvent.click(screen.getByText("Show 100 more"));
    expect(rows()).toHaveLength(200);
    set("From", "2026-12-01");
    await waitFor(() => expect(summary()).toBe(`500 records. Only the newest 500 of these days can be shown at once. ${back} fewer days, a person or what it was about.`));
    expect(rows()).toHaveLength(100); // a new list, from its beginning
    set("Who did it", "bola");
    await waitFor(() => expect(summary()).toBe("1 record."));
  });

  it("shows ids and roles to those who may not know the names, and links only to pages they may open", async () => {
    audit.mockResolvedValueOnce([event("e1", { actor_id: "uid-77" }), event("e2", { actor_id: "system", actor_roles: [], resource_type: "order", resource_id: "o1", action: "order.moved" })]);
    await show(["audit:read", "orders:read_all"]); // finance
    expect(await screen.findByText("uid-77")).toBeTruthy();
    expect([team, supportPeople].map((call) => call.mock.calls.length)).toEqual([0, 0]);
    expect(screen.getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual(["/orders/o1"]);
    expect(within(rows()[1]!).getByText("The platform itself")).toBeTruthy();
    fireEvent.click(button("Only this person: uid-77"));
    await waitFor(() => expect(asked()).toEqual({ ...NOTHING, actor_id: "uid-77" }));
    expect(screen.getByLabelText<HTMLSelectElement>("Who did it").value).toBe("uid-77");
  });

  it("has the names of those at the support desk for the one who may only know these", async () => {
    await show(["audit:read", "support:manage"]);
    await waitFor(() => expect(within(rows()[0]!).getByText("Bola A.")).toBeTruthy());
    expect(team).not.toHaveBeenCalled();
  });

  it("shows what a newer server writes, and records without details", async () => {
    audit.mockResolvedValueOnce([
      event("e1", { action: "restaurant_tag.taken_off", resource_type: "restaurant_tag", resource_id: "t1", details: undefined as never, actor_roles: ["restaurant_owner"] }),
      event("e2", { action: "user.roles_set", resource_type: "user", resource_id: "me-1", details: {}, actor_id: "me-1" }),
    ]);
    await show();
    expect(await screen.findByText("Shop tag: taken off")).toBeTruthy();
    expect(screen.getByText("Shop owner")).toBeTruthy();
    expect(within(rows()[1]!).getAllByText("You")).toHaveLength(2); // who did it, and whose account it is
    fireEvent.click(button("Everything about this: Shop tag t1"));
    await waitFor(() => expect(asked()).toEqual({ ...NOTHING, resource_type: "restaurant_tag", resource_id: "t1" }));
    expect(screen.getByLabelText<HTMLSelectElement>("What it was about").value).toBe("restaurant_tag");
  });

  it("can be asked for again when it could not be read", async () => {
    audit.mockRejectedValueOnce(new ApiError(503, "unavailable", "The log is not there"));
    await show();
    expect(await screen.findByText("The log is not there")).toBeTruthy();
    fireEvent.click(button("Try again"));
    expect(await screen.findByText("Shop: status changed")).toBeTruthy();
  });

  it("is read once, and again by itself only while a later look at it fails", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const pass = (seconds: number) => act(async () => { await vi.advanceTimersByTimeAsync(seconds * 1000); });
    const qc = await show();
    expect(await screen.findByText("Shop: status changed")).toBeTruthy();
    await pass(60);
    expect(audit).toHaveBeenCalledTimes(1); // nothing moves while somebody reads
    audit.mockRejectedValueOnce(new ApiError(503, "unavailable", "Not now"));
    await act(() => qc.invalidateQueries({ queryKey: ["audit"] }));
    expect(await screen.findByText("This list can't be checked right now. Trying again…")).toBeTruthy();
    expect(rows()).toHaveLength(1); // what was read stays
    await pass(11);
    expect([screen.queryByText(/Trying again/), audit.mock.calls.length]).toEqual([null, 3]);
    await pass(60);
    expect(audit).toHaveBeenCalledTimes(3);
  });

  it("says when there is nothing yet", async () => {
    audit.mockResolvedValueOnce([]);
    await show();
    expect(await screen.findByText("Nothing on record yet")).toBeTruthy();
  });
});
