import { ApiError, type AdminRiderRecord, type RiderProfile } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

const today = new Date().toLocaleDateString("en-CA", { timeZone: "Africa/Lagos" });
/** A time of today in Lagos. */
const at = (time: string) => new Date(`${today}T${time}:00+01:00`).toISOString();
const job = (n: number, over: Partial<AdminRiderRecord["jobs"][number]> = {}): AdminRiderRecord["jobs"][number] => ({
  id: `j${n}`, order_id: `o${n}`, code: `CODE${n}`, shop: "Jollof Junction", status: "completed", offered_at: at(`14:0${n}`), accepted_at: at(`14:1${n}`), reason: null, ended_by: null, ...over,
});
const RECORD: AdminRiderRecord = {
  rider: { uid: "r1", name: "Chidi Okafor", status: "active" }, days: 30, offers: 14, accepted: 12, declined: 1, missed: 2, handed_back: 3, taken_away: 4, delivered: 21, acceptance_rate: 0.857,
  on_time_rate: 0.904, to_shop_minutes: 8.6, wait_at_shop_minutes: 75, complaints: 5, rating: 4.84, rating_count: 12,
  reasons: [{ text: "Too far", count: 3 }, { text: "My bike broke down", count: 1 }],
  jobs: [
    job(1), job(2, { status: "cancelled", ended_by: "rider", reason: "My bike broke down", shop: null }), job(3, { status: "cancelled", ended_by: "watch" }),
    job(4, { status: "expired", accepted_at: null }), job(5, { status: "declined", accepted_at: null, reason: "Too far", code: null }),
    job(6, { status: "expired", accepted_at: null, unseen: true }),
  ],
};
const PROFILE = {
  uid: "r1", name: "Chidi Okafor", phone: "+2348000000303", vehicle: "motorcycle", is_online: true, active_order_ids: ["o1"], completed_deliveries: 1204, last_location_at: at("14:05"),
} as RiderProfile;

let record: (days: number) => AdminRiderRecord;
let permissions: string[];
const api = {
  me: { get: vi.fn(async () => ({ permissions })) },
  admin: {
    riderRecord: vi.fn(async (_uid: string, days: number) => record(days)),
    riders: vi.fn(async (): Promise<RiderProfile[]> => [{ ...PROFILE, uid: "r2", phone: "+2348000000999" }, PROFILE]),
    setRiderStatus: vi.fn(async (_uid: string, _status: string, _reason: string): Promise<void> => undefined),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));

const { default: RiderPage } = await import("./page");
const params = Object.assign(Promise.resolve({ id: "r1" }), { status: "fulfilled", value: { id: "r1" } });
const open = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><Suspense><RiderPage params={params} /></Suspense></QueryClientProvider>);
async function show() {
  open();
  return screen.findByRole("heading", { name: "Chidi Okafor" });
}
const figure = (label: string) => screen.getByText(label, { selector: "p" }).parentElement!.textContent;
const jobs = () => within(screen.getByRole("table")).getAllByRole("row").slice(1).map((tr) => within(tr).getAllByRole("cell").map((td) => td.textContent));
/** As a person does it: what is pressed has the focus. */
function press(name: string) {
  const button = screen.getByRole("button", { name });
  button.focus();
  fireEvent.click(button);
}

beforeEach(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
  record = () => RECORD;
  permissions = ["riders:manage", "applications:review", "support:manage"];
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("the team's page of a rider (ADR-0043)", () => {
  it("shows how they are doing, why they said no, and the jobs behind it", async () => {
    await show();
    expect(["Orders delivered", "Jobs taken", "On time", "On the way to the shop", "Waited at the shop", "Missed", "Turned down", "Gave back", "Did not come", "Complaints", "Rating"].map(figure)).toEqual([
      "Orders delivered21", "Jobs taken86%12 of 14 that they took, turned down or missed", "On time90%At the door as soon as they could be. A slow shop does not count against them",
      "On the way to the shop9 minFrom taking the job. Half of them sooner", "Waited at the shop1 h 15 minUntil they had it. That is up to the shop", "Missed2Asked with the app open, and no answer",
      "Turned down1", "Gave back3Took the job, but did not collect it", "Did not come4Not at the shop in time: another rider was called", "Complaints5From customers, about the rider",
      "Rating4.8 of 512 ratings in all",
    ]);
    expect([...screen.getByText("Too far", { selector: "dt" }).closest("dl")!.children].map((row) => row.textContent)).toEqual(["Too far3", "My bike broke down1"]);
    expect(jobs()).toEqual([
      ["2:01 PM", "2:11 PM", "#CODE1", "Jollof Junction", "Delivered it"], ["2:02 PM", "2:12 PM", "#CODE2", "—", "Gave it back“My bike broke down”"],
      ["2:03 PM", "2:13 PM", "#CODE3", "Jollof Junction", "Taken off: they did not come"], ["2:04 PM", "—", "#CODE4", "Jollof Junction", "Did not answer"],
      ["2:05 PM", "—", "—", "Jollof Junction", "Said no“Too far”"], ["2:06 PM", "—", "#CODE6", "Jollof Junction", "Their app was closed"],
    ]);
    expect(screen.getByRole("link", { name: "#CODE1" }).getAttribute("href")).toBe("/orders/o1");
    expect(screen.getByText("The rider sees the same figures in their app.")).toBeTruthy();
    expect(screen.queryByText(/These are the latest/)).toBeNull();
  });

  it("says what they do now, how to call them, and leads to their ID card and to their requests", async () => {
    await show();
    expect(await screen.findByText("Online")).toBeTruthy();
    expect(screen.getByText("motorcycle · 1 order now · seen 2:05 PM · 1,204 delivered since they started")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Call: +2348000000303" }).getAttribute("href")).toBe("tel:+2348000000303");
    expect((await screen.findByRole("link", { name: "ID card: Chidi Okafor" })).getAttribute("href")).toBe("/rider-kyc?rider=r1");
    expect(screen.getByRole("link", { name: "What they asked, and requests about their orders" }).getAttribute("href")).toBe("/support?show=every&rider=r1");
    cleanup();
    permissions = ["riders:manage"];
    await show();
    await act(async () => { await api.me.get.mock.results.at(-1)!.value; }); // what the role allows is known now
    expect([screen.queryByRole("link", { name: /^ID card/ }), screen.queryByRole("link", { name: /^What they asked/ })]).toEqual([null, null]);
  });

  it("can show other days, says when there is nothing to count yet, and when there are more jobs", async () => {
    record = (days) => (days === 30 ? RECORD : {
      ...RECORD, days, offers: 0, accepted: 0, delivered: 0, acceptance_rate: null, on_time_rate: null, to_shop_minutes: null, wait_at_shop_minutes: null, rating: 5, rating_count: 0, reasons: [], jobs: [],
    });
    await show();
    const days = screen.getByRole<HTMLSelectElement>("combobox", { name: "Figures of" });
    expect(days.value).toBe("30");
    fireEvent.change(days, { target: { value: "7" } });
    expect(await screen.findByText("No jobs in these days")).toBeTruthy();
    for (const label of ["Jobs taken", "On time", "On the way to the shop", "Waited at the shop", "Rating"]) expect(figure(label)).toContain("No data yet");
    expect(figure("Orders delivered")).toBe("Orders delivered0");
    expect(screen.getByText("They gave no reason, or had none to give.")).toBeTruthy();

    api.admin.riderRecord.mockRejectedValueOnce(new ApiError(503, "unavailable", "The figures are not there right now"));
    record = () => ({ ...RECORD, jobs: Array.from({ length: 100 }, (_, n) => job(1, { id: `j${n}` })) });
    fireEvent.change(days, { target: { value: "90" } });
    expect(await screen.findByText("The figures are not there right now")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Chidi Okafor" })).toBeTruthy(); // who it is stays
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("These are the latest 100.")).toBeTruthy();
    expect(api.admin.riderRecord.mock.calls).toEqual([["r1", 30], ["r1", 7], ["r1", 90], ["r1", 90]]);
  });

  it("is suspended for a reason; at the end of that the server decides what they are, and the page says it", async () => {
    await show();
    press("Suspend: Chidi Okafor");
    const suspend = within(screen.getByRole("dialog", { name: "Suspend Chidi Okafor?" }));
    expect(suspend.getByText("They get a message that they are suspended, without the reason.")).toBeTruthy();
    fireEvent.change(suspend.getByLabelText("Reason (required)"), { target: { value: "Rode off with an order" } });
    api.admin.setRiderStatus.mockImplementationOnce(async () => { record = () => ({ ...RECORD, rider: { ...RECORD.rider, status: "suspended" } }); });
    fireEvent.click(suspend.getByRole("button", { name: "Suspend them" }));
    expect(await screen.findByText("Suspended")).toBeTruthy();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.queryByText("Online")).toBeNull();
    expect(screen.queryByRole("status")).toBeNull();

    press("End the suspension: Chidi Okafor");
    const end = within(screen.getByRole("dialog", { name: "End the suspension of Chidi Okafor?" }));
    expect(end.getByText("If they were still waiting for the check of their ID card, that comes first, under Riders' ID cards.")).toBeTruthy();
    fireEvent.change(end.getByLabelText("Reason (required)"), { target: { value: "It was a mistake" } });
    // They still waited for the check of their ID card: the server says yes, and makes them wait for that again.
    api.admin.setRiderStatus.mockImplementationOnce(async () => { record = () => ({ ...RECORD, rider: { ...RECORD.rider, status: "pending" } }); });
    fireEvent.click(end.getByRole("button", { name: "End it" }));
    expect((await screen.findByRole("status")).textContent).toBe("Their ID card is not verified yet, so they can't go online.");
    expect(api.admin.setRiderStatus.mock.calls).toEqual([["r1", "suspended", "Rode off with an order"], ["r1", "active", "It was a mistake"]]);
    expect([screen.queryByText("Active"), screen.queryByText("Suspended"), screen.queryByRole("dialog")]).toEqual([null, null, null]);
    expect(screen.getByText("Not verified yet")).toBeTruthy();
    const next = screen.getByRole("link", { name: "Check the ID card: Chidi Okafor" });
    expect(next.getAttribute("href")).toBe("/rider-kyc?rider=r1");
    await waitFor(() => expect(document.activeElement).toBe(next.closest('[tabindex="-1"]'))); // the focus is where the button was
  });

  it("shows what they are now when a colleague was faster and the server says no", async () => {
    record = () => ({ ...RECORD, rider: { ...RECORD.rider, status: "suspended" } });
    await show();
    press("End the suspension: Chidi Okafor");
    const end = within(screen.getByRole("dialog"));
    fireEvent.change(end.getByLabelText("Reason (required)"), { target: { value: "It was a mistake" } });
    api.admin.setRiderStatus.mockImplementationOnce(async () => {
      record = () => ({ ...RECORD, rider: { ...RECORD.rider, status: "pending" } });
      throw new ApiError(409, "conflict", "Check this rider's ID card first, under Riders' ID cards. Verifying it lets them go online.");
    });
    fireEvent.click(end.getByRole("button", { name: "End it" }));
    expect((await screen.findByRole("status")).textContent).toBe("Their ID card is not verified yet, so they can't go online.");
    expect([screen.queryByRole("dialog"), screen.queryByRole("button", { name: /^End the suspension/ })]).toEqual([null, null]);
    expect(screen.getByRole("link", { name: "Check the ID card: Chidi Okafor" })).toBeTruthy();
  });

  it("opens without the list of riders, and can be asked for again when there is nothing", async () => {
    api.admin.riders.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    api.admin.riderRecord.mockRejectedValueOnce(new ApiError(503, "unavailable", "The figures are not there right now"));
    open();
    expect(await screen.findByText("The figures are not there right now")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { name: "Chidi Okafor" })).toBeTruthy();
    expect([screen.queryByRole("link", { name: /^Call/ }), screen.queryByText(/since they started/)]).toEqual([null, null]);
    expect(screen.getByText("We couldn't reach Yummy Chops.")).toBeTruthy(); // their number is missing, and why
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("link", { name: "Call: +2348000000303" })).toBeTruthy();
  });

  it("says that a rider does not exist, and leads back to the others", async () => {
    api.admin.riderRecord.mockRejectedValueOnce(new ApiError(404, "not_found", "Rider not found"));
    open();
    expect((await screen.findByRole("alert")).textContent).toContain("This rider does not exist");
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
    expect(screen.getByRole("link", { name: "All riders" }).getAttribute("href")).toBe("/riders");
  });

  it("says of somebody whose sign-up we turned down what helps, with one way to their ID card", async () => {
    record = () => ({ ...RECORD, rider: { ...RECORD.rider, status: "suspended", kyc_status: "rejected" } });
    await show();
    expect(screen.getByText("Sign-up turned down")).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe("They can sign up again in the rider app. Then you check their ID card.");
    expect((await screen.findAllByRole("link", { name: "ID card: Chidi Okafor" })).map((link) => link.getAttribute("href"))).toEqual(["/rider-kyc?rider=r1"]);
    expect(screen.queryByRole("button", { name: /suspension/ })).toBeNull();
  });
});
