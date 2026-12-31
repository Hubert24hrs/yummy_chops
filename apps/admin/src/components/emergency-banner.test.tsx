import { ApiError, type Emergency, type WatchAlert } from "@gudmeal/api-client";
import { focusManager, onlineManager, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/** A rider's emergency shows on every Command Centre page, with sound, until someone takes it. */
const alert: Emergency = {
  id: "t1", status: "escalated", description: "A car hit my bike", created_at: "2026-12-24T18:00:00Z", order_id: "o1",
  location: { lat: 6.4478, lng: 3.4723 }, location_age_seconds: 40,
  rider: { uid: "r1", name: "Chidi Okafor", phone: "+2348099999999", vehicle: "motorcycle" },
};
let open: Emergency[] = [];
let watch: WatchAlert[] = [];
let permissions: string[] = [];
const api = {
  me: { get: vi.fn(async () => ({ uid: "s1", permissions, name: "Ada Obi" })) },
  admin: {
    emergencies: vi.fn(async () => open), resolveTicket: vi.fn(async (_id: string, _body: object) => ({})),
    alerts: vi.fn(async () => ({ items: watch, counts: { normal: 0, high: 0, urgent: 0 } })),
    updateAlert: vi.fn(async (_id: string, _body: object) => ({})),
  },
};
const sound = vi.fn();
let path = "/orders";
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("@/lib/alarm", () => ({ soundAlarm: sound }));
vi.mock("next/navigation", () => ({ usePathname: () => path }));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: ReactNode }) => <a href={href}>{children}</a> }));

const { EmergencyBanner } = await import("./emergency-banner");
const page = (qc: QueryClient) => <QueryClientProvider client={qc}><EmergencyBanner /></QueryClientProvider>;
const show = () => {
  const qc = new QueryClient({ defaultOptions: { queries: { staleTime: 10_000, retry: 1 } } }); // as in providers.tsx
  const view = render(page(qc));
  return (to: string) => { path = to; view.rerender(page(qc)); };
};

beforeEach(() => {
  open = [alert];
  watch = [];
  permissions = ["support:manage"];
  path = "/orders";
  vi.clearAllMocks();
  document.title = "Command Centre";
});
afterEach(cleanup);

describe("rider emergencies", () => {
  it("say who, where, since when and on which order, and sound the alarm", async () => {
    show();
    const box = await screen.findByRole("alert");
    expect(box.textContent).toContain("Chidi Okafor");
    expect(box.textContent).toContain("A car hit my bike");
    expect(box.textContent).toContain("40 seconds ago");
    expect(screen.getByRole("link", { name: /Call \+2348099999999/ }).getAttribute("href")).toBe("tel:+2348099999999");
    expect(screen.getByRole("link", { name: /See on the map/ }).getAttribute("href")).toContain("6.4478,3.4723");
    expect(screen.getByRole("link", { name: /Order/ }).getAttribute("href")).toBe("/orders/o1");
    expect(sound).toHaveBeenCalled();
    expect(document.title).toContain("EMERGENCY");
  });

  it("an old or undated position is never shown as where the rider is now", async () => {
    open = [{ ...alert, location_age_seconds: 3 * 3600 }, { ...alert, id: "t2", location_age_seconds: null }, { ...alert, id: "t3", location: null, location_age_seconds: null }];
    show();
    const boxes = await screen.findAllByRole("alert");
    expect(boxes[0]!.textContent).toContain("3 hours ago: may have moved");
    expect(boxes[1]!.textContent).toContain("time unknown: may have moved");
    expect(boxes[2]!.textContent).toContain("Position unknown");
  });

  it("go quiet once someone has taken them, and stay until they are dealt with", async () => {
    show();
    api.admin.resolveTicket.mockImplementationOnce(async () => { open = [{ ...alert, status: "in_progress" }]; return {}; });
    fireEvent.click(await screen.findByRole("button", { name: "I'm on it" }));
    await waitFor(() => expect(api.admin.resolveTicket).toHaveBeenCalledWith("t1", expect.objectContaining({ status: "in_progress" })));
    expect(await screen.findByText(/Being handled/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "I'm on it" })).toBeNull();
    expect(document.title).toBe("Command Centre");
    fireEvent.click(screen.getByRole("button", { name: "The rider is safe" }));
    await waitFor(() => expect(api.admin.resolveTicket).toHaveBeenLastCalledWith("t1", expect.objectContaining({ status: "resolved" })));
  });

  it("say who has it, and ask once before somebody else closes it", async () => {
    HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
    HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
    open = [{ ...alert, status: "in_progress", assigned_name: "Super Admin" }];
    show();
    expect(await screen.findByText("Super Admin is on it")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "The rider is safe" }));
    const sure = within(screen.getByRole("dialog", { name: "Is the rider safe?" }));
    expect(sure.getByText(/^Super Admin is on it\./)).toBeTruthy();
    fireEvent.click(sure.getByRole("button", { name: "Back" }));
    expect([screen.queryByRole("dialog"), api.admin.resolveTicket.mock.calls]).toEqual([null, []]);
    fireEvent.click(screen.getByRole("button", { name: "The rider is safe" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, close it" }));
    await waitFor(() => expect(api.admin.resolveTicket).toHaveBeenCalledWith("t1", expect.objectContaining({ status: "resolved" })));
    cleanup();
    vi.clearAllMocks();
    open = [{ ...alert, status: "in_progress", assigned_to: "s1", assigned_name: "Ada Obi" }]; // that is me
    show();
    fireEvent.click(await screen.findByRole("button", { name: "The rider is safe" }));
    await waitFor(() => expect(api.admin.resolveTicket).toHaveBeenCalledTimes(1));
    expect(screen.queryByRole("dialog")).toBeNull();
    cleanup();
    open = [{ ...alert, status: "in_progress", assigned_to: "s2", assigned_name: "Ada Obi" }]; // somebody else with the same name
    show();
    fireEvent.click(await screen.findByRole("button", { name: "The rider is safe" }));
    expect(await screen.findByRole("dialog", { name: "Is the rider safe?" })).toBeTruthy();
    expect(api.admin.resolveTicket).toHaveBeenCalledTimes(1);
  });

  it("are short on a phone once somebody has them, with the rest a tap away; until then they stay large", async () => {
    const hidden = () => !!screen.getByText("A car hit my bike").closest(".max-sm\\:hidden");
    show();
    await screen.findByText("A car hit my bike");
    expect([hidden(), screen.queryByRole("button", { name: /^Show/ })]).toEqual([false, null]);
    cleanup();
    open = [{ ...alert, status: "in_progress", assigned_name: "Super Admin" }];
    show();
    const more = await screen.findByRole("button", { name: "Show: Chidi Okafor" });
    expect([hidden(), more.getAttribute("aria-expanded")]).toEqual([true, "false"]);
    fireEvent.click(more);
    expect([hidden(), screen.getByRole("button", { name: "Hide: Chidi Okafor" }).getAttribute("aria-expanded")]).toEqual([false, "true"]);
  });

  it("show nothing when there are none", async () => {
    open = [];
    show();
    await waitFor(() => expect(api.admin.emergencies).toHaveBeenCalled());
    expect(screen.queryByRole("alert")).toBeNull();
    expect(sound).not.toHaveBeenCalled();
  });

  it("say so when the alerts cannot be read: a quiet page must not look like a safe one", async () => {
    api.admin.emergencies.mockRejectedValue(new Error("offline"));
    show();
    expect((await screen.findByRole("status")).textContent).toContain("Emergency alerts can't be checked right now");
    api.admin.emergencies.mockImplementation(async () => open);
  });
});

const late: WatchAlert = {
  id: "watch-no_rider-o1", rule: "no_rider", title: "No rider found", text: "Nobody has taken order MX8DDT from Jollof Junction yet.",
  priority: "high", status: "open", minutes: 11, created_at: "2026-12-25T13:01:58Z", order_id: "o1", order_code: "MX8DDT",
  shop: { id: "r1", name: "Jollof Junction", phone: "+2348000000101" }, rider: null, assigned_name: null, resolution: null, notes: [],
};
const pass = (seconds: number) => act(async () => { await vi.advanceTimersByTimeAsync(seconds * 1000); });

describe("high and urgent alerts", () => {
  beforeEach(() => { vi.useFakeTimers({ shouldAdvanceTime: true }); open = []; });
  afterEach(() => { vi.useRealTimers(); });

  it("ring once on every page, and once more when they get urgent or come back", async () => {
    watch = [late];
    show();
    await pass(0.1);
    expect(screen.getByRole("alert").textContent).toBe("An alert needs somebody now");
    expect(screen.getByText(/Nobody has taken order MX8DDT/)).toBeTruthy();
    expect(document.title).toBe("ALERT (1) · Command Centre");
    expect(sound).toHaveBeenCalledTimes(1);
    watch = [{ ...late, minutes: 12 }];
    await pass(31);
    expect(api.admin.alerts.mock.calls.length).toBeGreaterThanOrEqual(4);
    expect(sound).toHaveBeenCalledTimes(1); // the same alert at the next checks is no news

    watch = [{ ...late, priority: "urgent", minutes: 21 }];
    await pass(11);
    expect(sound).toHaveBeenCalledTimes(2);
    watch = [];
    await pass(11);
    expect(screen.queryByRole("alert")).toBeNull();
    expect(document.title).toBe("Command Centre");
    watch = [{ ...late, priority: "urgent" }];
    await pass(11);
    expect(sound).toHaveBeenCalledTimes(3);
  });

  it("go quiet once somebody is on them, and normal ones never ring", async () => {
    watch = [{ ...late, id: "a1", priority: "normal" }, { ...late, id: "a2", status: "in_progress", assigned_name: "Ada" }];
    show();
    await pass(0.1);
    expect(sound).not.toHaveBeenCalled();
    expect(screen.queryByRole("alert")).toBeNull();

    watch = [late];
    await pass(11);
    api.admin.updateAlert.mockImplementationOnce(async () => { watch = [{ ...late, status: "in_progress", assigned_name: "Ada" }]; return {}; });
    fireEvent.click(screen.getByRole("button", { name: "I'm on it" }));
    await pass(0.1);
    expect(api.admin.updateAlert).toHaveBeenCalledWith("watch-no_rider-o1", { status: "in_progress" });
    expect(screen.queryByRole("alert")).toBeNull();
    expect(document.title).toBe("Command Centre");
  });

  it("show a few of many, and leave the list to the overview, which rings too", async () => {
    watch = [1, 2, 3, 4, 5].map((n) => ({ ...late, id: `a${n}`, title: `Alert ${n}` }));
    const go = show();
    await pass(0.1);
    const box = within(screen.getByRole("region", { name: "Urgent alerts" }));
    expect(box.getByRole("alert").textContent).toBe("5 alerts need somebody now");
    expect(box.getAllByRole("article").map((a) => a.getAttribute("aria-label"))).toEqual(["Alert 1", "Alert 2", "Alert 3"]);
    expect(box.getByRole("link", { name: "See all alerts" }).getAttribute("href")).toBe("/");

    document.title = "Command Centre"; // Next.js writes the title again with every page
    go("/");
    await pass(0.1);
    expect(screen.queryByRole("region", { name: "Urgent alerts" })).toBeNull();
    expect(document.title).toBe("ALERT (5) · Command Centre");
    watch = [...watch, { ...late, id: "a6" }];
    await pass(11);
    expect(sound).toHaveBeenCalledTimes(2);
  });

  it("leave the title to a rider's emergency", async () => {
    watch = [late];
    open = [alert];
    show();
    await pass(0.1);
    expect(document.title).toBe("EMERGENCY (1) · Command Centre");
    open = [];
    await pass(11);
    expect(document.title).toBe("ALERT (1) · Command Centre");
  });

  it("are for finance too, who are not asked about riders in need", async () => {
    permissions = ["orders:read_all", "payments:read"];
    watch = [{ ...late, id: "a7", rule: "refund_waiting", title: "A refund is waiting", order_id: null, order_code: null, shop: null }];
    show();
    await pass(0.1);
    expect(screen.getByText("A refund is waiting")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Refunds" }).getAttribute("href")).toBe("/refunds");
    expect(api.admin.emergencies).not.toHaveBeenCalled();
  });

  it("keep what is known when they can't be checked, and say so", async () => {
    watch = [late];
    show();
    await pass(0.1);
    api.admin.alerts.mockRejectedValue(new Error("offline"));
    await pass(11);
    expect(screen.getByRole("status").textContent).toBe("Alerts about orders and payments can't be checked right now. Trying again…");
    expect(screen.getByText("No rider found")).toBeTruthy();
    api.admin.alerts.mockImplementation(async () => ({ items: watch, counts: { normal: 0, high: 0, urgent: 0 } }));
    await pass(11);
    expect(screen.queryByRole("status")).toBeNull();
  });
});

describe("a page that nobody looks at, or that has no connection", () => {
  const offline = () => new ApiError(0, "network_error", "We couldn't reach Yummy Chops.");
  const notes = () => screen.queryAllByRole("status").map((note) => note.textContent);
  const CANT = [
    "Emergency alerts can't be checked right now. Trying again…", "Alerts about orders and payments can't be checked right now. Trying again…",
  ];
  beforeEach(() => { vi.useFakeTimers({ shouldAdvanceTime: true }); open = []; });
  afterEach(() => {
    vi.useRealTimers();
    focusManager.setFocused(undefined);
    onlineManager.setOnline(true);
  });

  it("goes on checking in the background after a check that failed", async () => {
    focusManager.setFocused(false);
    show();
    await pass(0.1);
    api.admin.emergencies.mockRejectedValueOnce(offline());
    api.admin.alerts.mockRejectedValueOnce(offline());
    await pass(10);
    expect(notes()).toEqual(CANT);
    open = [alert];
    watch = [late];
    await pass(10);
    expect(notes()).toEqual([]);
    expect(screen.getByText(/A car hit my bike/)).toBeTruthy();
    expect(screen.getByText("No rider found")).toBeTruthy();
    expect(sound).toHaveBeenCalled();
  });

  it("says so when the browser knows that it is offline, and looks at once when it is back", async () => {
    show();
    await pass(0.1);
    onlineManager.setOnline(false);
    api.admin.emergencies.mockRejectedValueOnce(offline());
    api.admin.alerts.mockRejectedValueOnce(offline());
    await pass(10);
    expect(notes()).toEqual(CANT);
    open = [alert];
    onlineManager.setOnline(true);
    await pass(0.1);
    expect(notes()).toEqual([]);
    expect(sound).toHaveBeenCalled();
  });

  it("sends an answer to a rider once, says at once when it did not go out, and does not send it later by itself", async () => {
    open = [alert];
    show();
    await pass(0.1);
    onlineManager.setOnline(false);
    api.admin.resolveTicket.mockRejectedValueOnce(offline());
    const take = screen.getByRole("button", { name: "I'm on it" });
    fireEvent.click(take);
    fireEvent.click(take);
    await pass(0.1);
    expect(screen.getByText("We couldn't reach Yummy Chops.")).toBeTruthy();
    expect(take).toHaveProperty("disabled", false);
    onlineManager.setOnline(true);
    await pass(0.1);
    expect(api.admin.resolveTicket).toHaveBeenCalledTimes(1);
  });

  it("asks again what this person may see: without that nothing would ring, and nothing would say so", async () => {
    focusManager.setFocused(false);
    open = [alert];
    api.me.get.mockRejectedValueOnce(offline());
    show();
    await pass(0.1);
    expect(notes()).toEqual(["Your access can't be checked right now. Trying again…"]);
    await pass(10);
    expect(notes()).toEqual([]);
    expect(sound).toHaveBeenCalled();
  });
});
