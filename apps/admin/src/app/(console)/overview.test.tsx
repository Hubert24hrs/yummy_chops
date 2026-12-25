import { ApiError } from "@gudmeal/api-client";
import { onlineManager, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

/** `GET /v1/admin/overview` as it was before the order watch (ADR-0040). */
const BEFORE = {
  as_of: "2026-12-25T13:01:58.742355Z", orders_today: 2, orders_by_status: { restaurant_accepted: 1, completed: 1 }, gmv_today_kobo: 770_938,
  platform_revenue_today_kobo: 130_000, active_orders: 3, stuck_orders: [{ id: "o1", short_code: "MX8DDT", status: "preparing", minutes_since_update: 31 }],
  riders_online: 4, riders_busy: 1, pending_applications: 0, open_tickets: 0, pending_refunds: 1, failed_refunds: 0, flagged_payments: 2,
};
const NOW = {
  ...BEFORE,
  active_by_status: { in_transit: 1, submitted_to_restaurant: 2 }, alerts: [], alert_counts: { normal: 0, high: 1, urgent: 1 },
  waiting_for_rider: [
    { order_id: "o1", code: "MX8DDT", shop: "Jollof Junction", since: "2026-12-25T12:30:58.159289Z", rounds: 2 },
    { order_id: "o2", code: "AB12CD", shop: "Ofada Hub", since: null, rounds: 0 },
  ],
  averages_today: { accept_minutes: 0.0, prep_minutes: 18.5, find_rider_minutes: null, delivery_minutes: 41.2 },
};
const alert = (id: string, title: string, priority: string) => ({
  id, rule: "no_rider", title, text: "Nobody has taken order MX8DDT yet.", priority, status: "open", minutes: 21, created_at: "2026-12-25T13:01:58Z",
  order_id: "o1", order_code: "MX8DDT", shop: null, rider: null, assigned_name: null, resolution: null, notes: [],
});
let overview: object = NOW;
let permissions: string[] = [];
const api = {
  me: { get: vi.fn(async () => ({ permissions })) },
  admin: {
    overview: vi.fn(async () => overview),
    analytics: vi.fn(async () => ({ series: [], forecast_next_7_days_orders: 0 })),
    alerts: vi.fn(async () => ({
      items: [alert("a1", "No rider found", "urgent"), alert("a2", "An order is not ready in time", "high")], counts: { normal: 0, high: 1, urgent: 1 },
    })),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: ReactNode }) => <a href={href}>{children}</a> }));

const { default: OverviewPage } = await import("./page");
const show = () => {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(<QueryClientProvider client={qc}><OverviewPage /></QueryClientProvider>);
  return qc;
};
/** The card with this heading. */
const card = async (heading: string) => within((await screen.findByRole("heading", { name: heading })).parentElement!);

beforeEach(() => { overview = NOW; permissions = ["orders:read_all", "support:manage", "analytics:read"]; });
afterEach(() => { cleanup(); onlineManager.setOnline(true); vi.clearAllMocks(); });

describe("the overview", () => {
  it("shows the orders in progress in the order they go through, whatever day they were placed", async () => {
    show();
    const links = (await card("Orders in progress")).getAllByRole("link");
    expect(links.map((a) => [a.textContent, a.getAttribute("href")])).toEqual([
      ["New order: 2", "/orders?status=submitted_to_restaurant"], ["On the way: 1", "/orders?status=in_transit"],
    ]);
    expect((await card("Today by status")).getAllByRole("link").map((a) => a.textContent)).toEqual(["Accepted: 1", "Completed: 1"]);
  });

  it("lists the open alerts, the most urgent first, with a way to deal with them", async () => {
    show();
    expect((await screen.findAllByRole("article")).map((a) => a.getAttribute("aria-label"))).toEqual(["No rider found", "An order is not ready in time"]);
    expect(screen.getAllByRole("button", { name: "I'm on it" })).toHaveLength(2);
    expect(screen.getByRole("button", { name: "Open an incident" })).toBeTruthy();
    expect(screen.getByText("1 urgent · 1 high · 0 normal")).toBeTruthy();
  });

  it("shows which orders wait for a rider, for how long by the server's clock, and how the search goes", async () => {
    show();
    const [first, second] = (await card("Waiting for a rider")).getAllByRole("link");
    expect(first!.getAttribute("href")).toBe("/orders/o1");
    expect(first!.textContent).toBe("#MX8DDT Jollof Junction2 searches found nobody31 min");
    expect(second!.textContent).toBe("#AB12CD Ofada Hub");
  });

  it("shows today's averages, and tells nothing measured from no time at all", async () => {
    show();
    const averages = await card("Averages today");
    const of = (what: string) => averages.getByText(what).nextElementSibling!.textContent;
    expect(["Shop answers after", "Order is ready after", "Rider is found after", "Order is at the door after"].map(of)).toEqual(["0 min", "18.5 min", "—", "41.2 min"]);
  });

  it("says so when there is nothing to do", async () => {
    overview = { ...NOW, active_by_status: {}, waiting_for_rider: [], orders_by_status: {}, flagged_payments: 0 };
    api.admin.alerts.mockResolvedValueOnce({ items: [], counts: { normal: 0, high: 0, urgent: 0 } });
    show();
    for (const text of ["No order is in progress.", "No order is waiting for a rider.", "Nothing needs anybody right now.", "No orders yet today.", "No payment and no refund went wrong."]) {
      expect(await screen.findByText(text)).toBeTruthy();
    }
  });

  it("works with an answer from before, and for a role that may not see alerts", async () => {
    overview = BEFORE;
    permissions = ["orders:read_all"];
    show();
    expect(await screen.findByText("2 flagged payments · 1 refunds")).toBeTruthy();
    for (const heading of ["Orders in progress", "Waiting for a rider", "Averages today", "Open alerts"]) expect(screen.queryByRole("heading", { name: heading })).toBeNull();
    expect(api.admin.alerts).not.toHaveBeenCalled();
  });

  it("keeps the last numbers when it can't be asked again, and says that they may be old", async () => {
    const qc = show();
    await card("Averages today");
    onlineManager.setOnline(false); // the browser knows it, and says so instead of waiting
    api.admin.overview.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    await act(() => qc.refetchQueries({ queryKey: ["overview"] }));
    expect((await screen.findByRole("status")).textContent).toBe("The numbers on this page can't be checked right now. Trying again…");
    expect(await card("Averages today")).toBeTruthy();
  });

  it("can be asked again when it could not be read at all, and shows the alerts that ring meanwhile", async () => {
    api.admin.overview.mockRejectedValueOnce(new ApiError(503, "unavailable", "The server is busy"));
    show();
    expect(await screen.findByText("The server is busy")).toBeTruthy();
    const alarm = within(await screen.findByRole("article", { name: "No rider found" })); // the banner leaves them to this page
    fireEvent.click(alarm.getByRole("button", { name: "Solved" }));
    fireEvent.change(alarm.getByRole("textbox"), { target: { value: "Musa takes it" } });
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await card("Averages today")).toBeTruthy();
    expect(screen.getByDisplayValue("Musa takes it")).toBeTruthy(); // what somebody was typing is still there
  });
});
