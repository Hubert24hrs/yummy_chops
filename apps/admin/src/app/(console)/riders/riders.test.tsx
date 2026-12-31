import { ApiError, type RiderProfile } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

const rider = (uid: string, name: string, status: string, over: Partial<RiderProfile> = {}): RiderProfile => ({
  uid, name, status, phone: null, vehicle: "motorcycle", is_online: false, active_order_ids: [], completed_deliveries: 0, rating: 5, rating_count: 0, acceptance_rate: 1,
  last_location: null, last_location_at: null, record: null, ...over,
});
const RECORD: NonNullable<RiderProfile["record"]> = {
  days: 30, offers: 20, accepted: 17, declined: 1, missed: 2, handed_back: 3, taken_away: 4, delivered: 21, acceptance_rate: 0.85, on_time_rate: 0.904,
  to_shop_minutes: 9, wait_at_shop_minutes: 6, complaints: 5, at: "2026-12-26T02:00:00Z",
};
const TEAM = [rider("r1", "Ada New", "pending"), rider("r2", "Bayo Out", "suspended"), rider("r3", "Chidi On", "active")];
let riders: RiderProfile[];
let permissions: string[];
const api = {
  me: { get: vi.fn(async () => ({ permissions })) },
  admin: {
    riders: vi.fn(async () => riders),
    setRiderStatus: vi.fn(async (_uid: string, _status: string, _reason: string): Promise<void> => undefined),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("./live-map", () => ({ LiveRidersMap: () => null }));

const { default: RidersPage } = await import("./page");
const show = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><RidersPage /></QueryClientProvider>);
const row = async (name: string) => within((await screen.findByRole("link", { name })).closest("tr")!);
const cells = async (name: string) => (await row(name)).getAllByRole("cell").map((td) => td.textContent);

beforeEach(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
  riders = TEAM;
  permissions = ["riders:manage", "applications:review"];
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("the riders in the Command Centre", () => {
  it("has how each did lately (ADR-0043), and what they do now", async () => {
    const seen = new Date(`${new Date().toLocaleDateString("en-CA", { timeZone: "Africa/Lagos" })}T14:05:00+01:00`).toISOString();
    riders = [
      rider("r4", "Dayo Fast", "active", { is_online: true, active_order_ids: ["o1", "o2"], last_location_at: seen, rating: 4.84, rating_count: 12, record: RECORD }),
      rider("r5", "Emeka New", "active", { active_order_ids: ["o3"] }),
    ];
    show();
    expect(await cells("Dayo Fast")).toEqual(["Dayo Fastmotorcycle", "ActiveOnline2 orders nowSeen 2:05 PM", "21", "85%", "90%", "2", "3", "4", "5", "4.8 (12)", "Suspend"]);
    // Nobody has rated them: the 5 stars they start with are not a rating.
    expect(await cells("Emeka New")).toEqual(["Emeka Newmotorcycle", "ActiveOffline1 order now", "No data yet", "—", "—", "—", "—", "—", "—", "—", "Suspend"]);
    expect(screen.getByRole("link", { name: "Dayo Fast" }).getAttribute("href")).toBe("/riders/r4");
  });

  it("puts those first who need a look, when asked to", async () => {
    riders = [
      rider("a", "Ade", "active", { record: { ...RECORD, on_time_rate: null, complaints: 0 } }), rider("b", "Bola", "active", { rating: 3.1, rating_count: 4, record: { ...RECORD, complaints: 2 } }),
      rider("c", "Chika", "active"), rider("d", "Dan", "active", { record: { ...RECORD, on_time_rate: 0.5, complaints: 9 } }),
    ];
    show();
    const sort = screen.findByLabelText("Sort by");
    const names = () => screen.getAllByRole("link").map((link) => link.textContent);
    const by = async (way: string) => {
      const select = await sort;
      fireEvent.change(select, { target: { value: within(select).getByRole<HTMLOptionElement>("option", { name: way }).value } });
      return names();
    };
    expect(await by("Name")).toEqual(["Ade", "Bola", "Chika", "Dan"]);
    expect(await by("Least often on time first")).toEqual(["Dan", "Bola", "Ade", "Chika"]);
    expect(await by("Most complaints first")).toEqual(["Dan", "Bola", "Ade", "Chika"]);
    expect(await by("Lowest rating first")).toEqual(["Bola", "Ade", "Chika", "Dan"]);
  });

  it("sends the team to the ID card of a new rider, if they may check it", async () => {
    show();
    const fresh = await row("Ada New");
    expect(fresh.getByText("Not verified yet")).toBeTruthy();
    expect((await fresh.findByRole("link", { name: "Check the ID card: Ada New" })).getAttribute("href")).toBe("/rider-kyc?rider=r1");
    expect(fresh.queryByRole("button")).toBeNull();
    cleanup();
    permissions = ["riders:manage"];
    show();
    await row("Ada New");
    await act(async () => { await api.me.get.mock.results.at(-1)!.value; }); // what the role allows is known now
    expect((await row("Ada New")).queryByRole("link", { name: /^Check/ })).toBeNull();
  });

  it("says of somebody whose sign-up we turned down what helps, and never offers to end a suspension", async () => {
    riders = [rider("r6", "Kelechi No", "suspended", { kyc_status: "rejected", last_location_at: "2026-12-26T13:05:00Z" }), rider("r7", "Lola Out", "suspended", { kyc_status: "verified" })];
    show();
    const refused = await row("Kelechi No");
    expect(refused.getByText("Sign-up turned down")).toBeTruthy();
    expect(refused.getByText("They can sign up again in the rider app. Then you check their ID card.")).toBeTruthy();
    expect((await refused.findByRole("link", { name: "ID card: Kelechi No" })).getAttribute("href")).toBe("/rider-kyc?rider=r6");
    expect([refused.queryByText("Suspended"), refused.queryByRole("button")]).toEqual([null, null]);
    const suspended = await row("Lola Out");
    expect([suspended.getByText("Suspended"), suspended.getByRole("button", { name: "End the suspension: Lola Out" })]).toHaveLength(2);
  });

  it("suspends a rider for a reason", async () => {
    show();
    fireEvent.click((await row("Chidi On")).getByRole("button", { name: "Suspend: Chidi On" }));
    const box = within(screen.getByRole("dialog", { name: "Suspend Chidi On?" }));
    fireEvent.change(box.getByLabelText("Reason (required)"), { target: { value: "Rode off with an order" } });
    api.admin.setRiderStatus.mockImplementationOnce(async () => { riders = [rider("r3", "Chidi On", "suspended")]; });
    fireEvent.click(box.getByRole("button", { name: "Suspend them" }));
    expect(await screen.findByRole("button", { name: "End the suspension: Chidi On" })).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(api.admin.setRiderStatus.mock.calls).toEqual([["r3", "suspended", "Rode off with an order"]]);
  });

  it("ends a suspension, and shows what the server makes of it: an ID card that nobody checked comes first", async () => {
    show();
    fireEvent.click((await row("Bayo Out")).getByRole("button", { name: "End the suspension: Bayo Out" }));
    const box = within(screen.getByRole("dialog", { name: "End the suspension of Bayo Out?" }));
    fireEvent.change(box.getByLabelText("Reason (required)"), { target: { value: "Back from leave" } });
    const turnedDown = "This rider's sign-up was turned down. They can sign up again in the rider app, and then you check their ID card under Riders' ID cards.";
    api.admin.setRiderStatus.mockRejectedValueOnce(new ApiError(409, "conflict", turnedDown));
    fireEvent.click(box.getByRole("button", { name: "End it" }));
    expect(await box.findByText(turnedDown)).toBeTruthy();
    api.admin.setRiderStatus.mockImplementationOnce(async () => { riders = [rider("r2", "Bayo Out", "pending")]; });
    fireEvent.click(box.getByRole("button", { name: "End it" }));
    expect((await screen.findByRole("link", { name: "Check the ID card: Bayo Out" })).getAttribute("href")).toBe("/rider-kyc?rider=r2");
    expect(api.admin.setRiderStatus.mock.calls.at(-1)).toEqual(["r2", "active", "Back from leave"]);
    expect(screen.getByText("Not verified yet")).toBeTruthy();
    expect(screen.queryByText("Active")).toBeNull();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("can be asked for again when it can't be read", async () => {
    api.admin.riders.mockRejectedValueOnce(new ApiError(503, "unavailable", "The riders are not there right now"));
    show();
    expect(await screen.findByText("The riders are not there right now")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("link", { name: "Chidi On" })).toBeTruthy();
  });
});
