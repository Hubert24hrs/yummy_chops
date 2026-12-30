import { ApiError, formatWhen, type SupportStats, type SupportTicket, type WatchAlert } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

const address = vi.hoisted(() => ({ query: "", changed: () => {} }));
const replace = vi.fn((to: string) => { address.query = to.split("?")[1] ?? ""; address.changed(); });
vi.mock("next/navigation", async () => {
  const { useSyncExternalStore } = await import("react");
  const subscribe = (changed: () => void) => { address.changed = changed; return () => {}; };
  return {
    useRouter: () => ({ replace }),
    useSearchParams: () => new URLSearchParams(useSyncExternalStore(subscribe, () => address.query)),
  };
});
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a> }));

const ago = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();
const ticket = (over: Partial<SupportTicket> = {}): SupportTicket => ({
  id: "t1", reference: "HELP-6XMF9A", order_id: "o1", order_code: "6YXXN3", restaurant_name: "Jollof Junction", restaurant_id: "r1", category: "missing_item",
  category_label: "Something is missing", description: "The drink was not in the bag.", lines: [], photos: 0, status: "open", status_label: "Waiting for our team", resolution: null,
  created_at: ago(60), updated_at: ago(60), opened_by: "c1", opened_by_role: "customer", opened_by_name: "Ada Obi", missing_item_ids: [], priority: "high", channel: "app",
  messages: [], notes: [], shop_response: null, assigned_to: null, assigned_name: null, waiting_since: ago(60), answer_due_at: ago(-60), solve_due_at: ago(-600), overdue: false, ...over,
});
/** What an older server sends of a request. */
const OLD = {
  id: "t0", order_id: null, category: "ai_answer", description: "The answer was wrong", status: "in_progress", resolution: null, created_at: ago(90), updated_at: ago(90),
  opened_by: "c9", missing_item_ids: [], priority: "normal", channel: "web",
} as SupportTicket;
const STATS: SupportStats = {
  days: 30, opened: 12, solved: 9, first_answer_minutes: 42, solve_hours: 5.5, on_time_percent: 92, overdue: 1, rating: 4.6, ratings: 5,
  by_category: [{ category: "missing_item", label: "Something is missing", count: 8 }], by_person: [{ uid: "s1", name: "Chidi Eze", requests: 7, solved: 6, rating: 4.5 }],
};
let permissions: string[];
let stats: SupportStats;
type Asked = { status?: string; category?: string; restaurant_id?: string; rider_id?: string; assigned_to?: string; overdue?: boolean; q?: string; before?: string };
const tickets = vi.fn(async (_asked: Asked): Promise<SupportTicket[]> => [ticket()]);
const supportStats = vi.fn(async (_days: number) => stats);
const updateAlert = vi.fn(async (..._sent: unknown[]) => ({}));
let alerts: WatchAlert[];
const api = { me: { get: async () => ({ uid: "me1", permissions }) }, admin: { tickets, supportStats, updateAlert, alerts: async () => ({ items: alerts, counts: { urgent: 0, high: 0, normal: 0 } }) } };
vi.mock("@/lib/api", () => ({ useApi: () => api }));

const { default: SupportPage } = await import("./page");
const show = (query = "") => {
  address.query = query;
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><SupportPage /></QueryClientProvider>);
};
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
/** The questions to the server, without what was left out. */
const asked = () => tickets.mock.calls.map(([q]) => JSON.parse(JSON.stringify(q)) as Asked);
const requests = () => screen.getAllByRole("listitem");

beforeEach(() => {
  permissions = ["support:manage", "users:read", "orders:read_all"];
  stats = STATS;
  alerts = [];
  tickets.mockReset().mockResolvedValue([ticket()]);
  supportStats.mockReset().mockImplementation(async () => stats);
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("the list of requests", () => {
  it("opens on all open ones: what, who, how urgent, how far, and who has it", async () => {
    tickets.mockResolvedValue([
      ticket(), ticket({ id: "t2", reference: "HELP-3U6ZR4", category: "payment", category_label: "Pay and payouts", opened_by_role: "rider", opened_by_name: "Musa Bello", order_id: null, priority: "urgent", assigned_to: "s1", assigned_name: "Chidi Eze", status: "in_progress", status_label: "Our team is on it", waiting_since: null }),
    ]);
    show();
    const first = await screen.findByRole("link", { name: "Something is missing HELP-6XMF9A" });
    expect(first.getAttribute("href")).toBe("/support/t1");
    expect(requests().map((li) => li.textContent)).toEqual([
      expect.stringMatching(/High.*Waiting for our team.*The drink was not in the bag\..*Ada Obi \(customer\).*Order #6YXXN3.*Jollof Junction.*Not taken.*Waits since/),
      expect.stringMatching(/Urgent.*Pay and payouts HELP-3U6ZR4.*Our team is on it.*Musa Bello \(rider\).*With Chidi Eze.*Asked/),
    ]);
    expect(asked()).toEqual([{ status: "active" }]);
    expect(screen.getByRole("button", { name: "All open" }).getAttribute("aria-pressed")).toBe("true");
    expect(screen.queryByRole("button", { name: "Show older ones" })).toBeNull(); // they came all at once
  });

  it("says since when a request is overdue: the first of its times that has passed", async () => {
    const late = ago(30);
    tickets.mockResolvedValue([
      ticket({ overdue: true, answer_due_at: late, solve_due_at: ago(5) }), ticket({ id: "t2", overdue: true, answer_due_at: null, solve_due_at: ago(-1) }), ticket({ id: "t3" }),
    ]);
    show("show=overdue");
    await screen.findAllByRole("link", { name: /Something is missing/ });
    expect(asked()).toEqual([{ status: "active", overdue: true }]);
    const [first, second, third] = requests().map((li) => li.textContent!);
    expect(first).toContain(`Overdue since ${formatWhen(late)}`);
    expect([second!.includes("Overdue"), second!.includes("Overdue since")]).toEqual([true, false]); // this computer's clock is behind
    expect(third).not.toContain("Overdue");
  });

  it("has a list of mine, of those that nobody has, and of the solved ones", async () => {
    tickets.mockResolvedValue([ticket(), ticket({ id: "t2", reference: "HELP-AAAAAA", assigned_to: "s1", assigned_name: "Chidi Eze" })]);
    show();
    await waitFor(() => expect(requests()).toHaveLength(2));
    press("Not taken");
    expect(replace).toHaveBeenLastCalledWith("/support?show=free");
    await waitFor(() => expect(requests()).toHaveLength(1));
    expect(requests()[0]!.textContent).toContain("HELP-6XMF9A");
    press("Mine");
    await waitFor(() => expect(asked().at(-1)).toEqual({ status: "active", assigned_to: "me" }));
    tickets.mockResolvedValue([]);
    press("Solved");
    await waitFor(() => expect(asked().at(-1)).toEqual({ status: "resolved" }));
    expect(await screen.findByText("No solved requests")).toBeTruthy();
  });

  it("has those that went up to a senior, late or not, but no rider's emergency: that is on top of every page", async () => {
    const up = { status: "escalated", status_label: "Passed on to a senior member of our team" } as const;
    tickets.mockResolvedValue([ticket({ id: "t3", reference: "HELP-RIDER1", emergency: true, ...up }), ticket({ id: "t2", reference: "HELP-SENIOR", ...up }), ticket()]);
    show("show=senior"); // where the alert about them leads
    await waitFor(() => expect(requests().map((li) => li.textContent)).toEqual([expect.stringMatching(/HELP-SENIOR.*Passed on to a senior member of our team/)]));
    expect(screen.getByRole("button", { name: "For a senior" }).getAttribute("aria-pressed")).toBe("true");
    expect(asked()).toEqual([{ status: "active" }]);
    cleanup();
    tickets.mockResolvedValue([ticket()]);
    show("show=senior");
    expect(await screen.findByText("No request waits for a senior")).toBeTruthy();
  });

  it("shows older ones page by page, until there are none", async () => {
    const [first, second] = [ago(100), ago(200)];
    tickets.mockImplementation(async ({ before }) => (before === first ? [ticket({ id: "t2", reference: "HELP-SECOND", created_at: second })] : before ? [] : [ticket({ created_at: first })]));
    show("show=every");
    await screen.findByText("HELP-6XMF9A");
    press("Show older ones");
    expect(await screen.findByText("HELP-SECOND")).toBeTruthy();
    expect(asked()).toEqual([{}, { before: first }]);
    press("Show older ones");
    expect(await screen.findByText("There are no older ones.")).toBeTruthy();
    expect(asked().at(-1)).toEqual({ before: second });
    expect(screen.queryByRole("button", { name: "Show older ones" })).toBeNull();
    expect(requests()).toHaveLength(2);
  });

  it("finds one by its number among all of them; what was typed is in no address", async () => {
    show("show=mine");
    await screen.findByText("HELP-6XMF9A");
    tickets.mockResolvedValue([ticket({ id: "t5", reference: "HELP-7K2M9Q", status: "resolved", status_label: "Solved", resolved_at: ago(3), waiting_since: null })]);
    fireEvent.change(screen.getByRole("searchbox", { name: "Find a request" }), { target: { value: " help-7k2m9q " } });
    press("Search");
    expect(await screen.findByText("HELP-7K2M9Q")).toBeTruthy();
    expect(asked().at(-1)).toEqual({ q: "help-7k2m9q" });
    expect(requests()[0]!.textContent).toMatch(/Solved.*Solved/);
    expect(replace).not.toHaveBeenCalled();
    tickets.mockResolvedValue([]);
    fireEvent.change(screen.getByRole("searchbox", { name: "Find a request" }), { target: { value: "HELP-000000" } });
    press("Search");
    expect(await screen.findByText("Nothing found")).toBeTruthy();
    press("Back to the list");
    await waitFor(() => expect(asked().at(-1)).toEqual({ status: "active", assigned_to: "me" }));
  });

  it("shows only those about one shop, when it is opened from there", async () => {
    show("show=every&shop=r1");
    expect(await screen.findByText(/Only about Jollof Junction\./)).toBeTruthy();
    expect(asked()).toEqual([{ restaurant_id: "r1" }]);
    press("Solved");
    expect(replace).toHaveBeenLastCalledWith("/support?show=solved&shop=r1");
    await waitFor(() => expect(asked().at(-1)).toEqual({ status: "resolved", restaurant_id: "r1" }));
    press("Show those about all shops");
    await waitFor(() => expect(asked().at(-1)).toEqual({ status: "resolved" }));
  });

  it("shows only what one rider asked and what is about their orders, when it is opened from there", async () => {
    const said = ticket({ rider_id: "u7", rider_name: "Chidi Okafor" });
    const their = ticket({ id: "t2", opened_by: "u7", opened_by_role: "rider", opened_by_name: "Chidi O." });
    tickets.mockResolvedValue([their, said]);
    show("show=every&rider=u7");
    expect(await screen.findByText(/Only what Chidi Okafor asked, and requests about orders that they carried\./)).toBeTruthy();
    expect(asked()).toEqual([{ rider_id: "u7" }]);
    tickets.mockResolvedValue([their]);
    press("Overdue");
    expect(replace).toHaveBeenLastCalledWith("/support?show=overdue&rider=u7");
    expect(await screen.findByText(/Only what Chidi O\. asked/)).toBeTruthy();
    expect(asked().at(-1)).toEqual({ status: "active", overdue: true, rider_id: "u7" });
    tickets.mockResolvedValue([]);
    press("Solved");
    expect(await screen.findByText(/Only what one rider asked/)).toBeTruthy(); // nothing says what they are called
    press("Show everybody's requests");
    expect(replace).toHaveBeenLastCalledWith("/support?show=solved");
    await waitFor(() => expect(asked().at(-1)).toEqual({ status: "resolved" }));
    expect(screen.queryByText(/asked, and requests about/)).toBeNull();
  });

  it("keeps the incidents, also solved ones that belong to no order", async () => {
    tickets.mockResolvedValue([
      ticket({
        id: "watch-manual-1", reference: undefined, category: "operations", category_label: "An alert", rule: "manual", title: "Admiralty Way is flooded", description: "Riders can't get through.", order_id: null,
        order_code: null, restaurant_id: null, restaurant_name: null, priority: "normal", status: "resolved", resolution: "The water is gone", assigned_name: "Chidi Eze", opened_by: "s1",
        notes: [{ at: ago(20), by: "Chidi Eze", text: "Solved. The water is gone" }],
      }),
      ticket({ id: "watch-2", category: "operations", rule: "shop_rejections", title: "A shop turns many orders down", description: "Jollof Junction turned 3 orders down.", order_id: null, restaurant_id: "r1", restaurant_name: null, status: "open" }),
    ]);
    permissions = ["support:manage", "restaurants:manage"];
    show("show=incidents");
    const flooded = await screen.findByRole("article", { name: "Admiralty Way is flooded" });
    expect(asked()).toEqual([{ category: "operations" }]);
    expect(within(flooded).getByText("Solved")).toBeTruthy();
    expect(flooded.textContent).toMatch(/Chidi Eze: Solved\. The water is gone/);
    expect(within(flooded).queryByRole("button")).toBeNull();
    const open = screen.getByRole("article", { name: "A shop turns many orders down" });
    expect(within(open).getByRole("link", { name: "About the shop" }).getAttribute("href")).toBe("/restaurants/r1");
    fireEvent.click(within(open).getByRole("button", { name: "I'm on it" }));
    await waitFor(() => expect(updateAlert).toHaveBeenCalledWith("watch-2", { status: "in_progress" }));
    expect(screen.getByText(/Alerts about money are only here for those who may see payments/)).toBeTruthy();
    expect(screen.queryByRole("searchbox")).toBeNull();
  });

  it("says of an open incident what the overview says of it, also when it is older than the ones on the first page", async () => {
    const late = ticket({ id: "watch-1", category: "operations", rule: "not_ready", title: "An order is not ready in time", description: "It should be ready.", created_at: ago(45), restaurant_name: null });
    const solved = ticket({ id: "watch-2", category: "operations", rule: "manual", title: "Admiralty Way is flooded", description: "Riders can't get through.", order_id: null, status: "resolved" });
    const alert = (id: string, title: string, shop: string): WatchAlert => ({
      id, rule: "not_ready", title, text: "It should be ready.", priority: "high", status: "open", minutes: 48, created_at: ago(45), order_id: "o1", order_code: "S9HUR4", assigned_name: null, resolution: null,
      notes: [], shop: { id: shop, name: "Jollof Junction", phone: "+2348011112222" }, rider: null,
    });
    tickets.mockResolvedValue([late, solved]);
    alerts = [alert("watch-1", "An order is not ready in time", "r1"), alert("watch-0", "An older one", "r2")];
    show("show=incidents");
    const card = await screen.findByRole("article", { name: "An order is not ready in time" });
    await waitFor(() => expect(within(screen.getByRole("article", { name: "An order is not ready in time" })).getByRole("link", { name: "Call Jollof Junction" })).toBeTruthy());
    expect(card.textContent).toContain("For 48 min");
    expect(within(card).getByRole("link", { name: "Order #S9HUR4" })).toBeTruthy();
    const titles = () => screen.getAllByRole("article").map((a) => a.getAttribute("aria-label"));
    expect(titles()).toEqual(["An order is not ready in time", "An older one", "Admiralty Way is flooded"]);
    cleanup();
    show("show=incidents&shop=r1"); // from the page of a shop
    await screen.findByRole("article", { name: "Admiralty Way is flooded" });
    await waitFor(() => expect(titles()).toEqual(["An order is not ready in time", "Admiralty Way is flooded"]));
  });

  it("does not break on a request from an older server, or an unknown list in the address", async () => {
    tickets.mockResolvedValue([OLD]);
    show("show=constructor");
    expect((await screen.findByRole("link", { name: "ai answer Request" })).getAttribute("href")).toBe("/support/t0");
    expect(requests()[0]!.textContent).toMatch(/Normal.*Our team is on it.*A customer.*Not taken.*Asked/);
    expect(asked()).toEqual([{ status: "active" }]);
  });

  it("says why there is no list, and tries again", async () => {
    tickets.mockRejectedValue(new ApiError(500, "internal", "Our server has a problem"));
    show();
    const problem = await screen.findByRole("alert");
    expect(problem.textContent).toContain("Our server has a problem");
    tickets.mockResolvedValue([]);
    fireEvent.click(within(problem).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("No open requests")).toBeTruthy();
  });

  it("sends only those who may to the customers' page", async () => {
    show();
    expect((await screen.findByRole("link", { name: "Find the customer" })).getAttribute("href")).toBe("/customers");
    cleanup();
    permissions = ["support:manage"];
    show();
    await screen.findByText("HELP-6XMF9A");
    expect(screen.queryByRole("link", { name: "Find the customer" })).toBeNull();
  });
});

describe("the figures on top", () => {
  const figure = (name: string) => screen.getByText(name).parentElement!.textContent;

  it("says how fast we are, for the days that are chosen", async () => {
    show();
    await screen.findByText("First answer");
    expect(["Requests", "First answer", "Answered in time", "Solved after", "Overdue", "How people rate our help"].map((name) => (name === "Overdue" ? "" : figure(name)))).toEqual([
      "Requests129 solved", "First answer42 minHalf of them came sooner", "Answered in time92%Of the first answers", "Solved after5 h 30 minHalf of them sooner", "", "How people rate our help4.6 of 55 ratings",
    ]);
    expect(screen.getByText("Something is missing", { selector: "dt" }).parentElement!.textContent).toBe("Something is missing8");
    expect(screen.getByText("Chidi Eze").parentElement!.textContent).toBe("Chidi Eze7, 6 solved, rated 4.5");
    fireEvent.change(screen.getByRole("combobox", { name: "Figures of" }), { target: { value: "7" } });
    await waitFor(() => expect(supportStats).toHaveBeenLastCalledWith(7));
  });

  it("says that there is no data yet, which is not zero", async () => {
    stats = { ...STATS, opened: 0, solved: 0, first_answer_minutes: null, solve_hours: null, on_time_percent: null, overdue: 0, rating: null, ratings: 0, by_category: [], by_person: [] };
    show();
    expect(await screen.findAllByText("No data yet")).toHaveLength(4);
    expect(figure("Requests")).toBe("Requests00 solved");
    expect(screen.queryByText("What they were about, and who had them")).toBeNull();
  });

  it("are asked for again when they could not be read, and the list is there all the same", async () => {
    supportStats.mockRejectedValueOnce(new ApiError(0, "network_error", "No connection"));
    show();
    const problem = await screen.findByRole("alert");
    expect(await screen.findByText("HELP-6XMF9A")).toBeTruthy();
    fireEvent.click(within(problem).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("First answer")).toBeTruthy();
  });
});
