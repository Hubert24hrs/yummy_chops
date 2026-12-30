import { ApiError, type HubBoard, type HubItem, type WaybillHub } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

const hub = (id: string, name: string, over: Partial<WaybillHub> = {}): WaybillHub => ({
  id, name, city: "lagos", city_name: "Lagos", kind: "gm_hub", address: "1 Herbert Macaulay Way", location: { lat: 6.5, lng: 3.4 }, phone: "08010000000", hours: "8 AM to 6 PM",
  accepts_dropoff: true, offers_collection: true, is_sample: false, ...over,
});
const item = (code: string, over: Partial<HubItem> = {}): HubItem => ({
  order_id: `o-${code}`, tracking_code: code, status: "paid", stage: "awaiting_dropoff", label: "Waiting for drop-off", origin: "Lagos", destination: "Enugu", first_mile: "dropoff",
  last_mile: "collect", size: "small", weight_kg: 2, category: "clothing", description: "Two shirts", sender: { name: "Ada", phone: "08011111111" }, recipient: { name: "Emeka", phone: "08022222222" },
  carrier: "Peace Mass", trip_reference: null, eta_text: "Tue 29 Dec", updated_at: "2026-12-20T13:20:00Z", ...over,
});
const [EXPECTED, HERE, HERE2, COMING, COLLECT] = ["YCW22222222", "YCW33333333", "YCW44444444", "YCW55555555", "YCW66666666"] as const;
const BOARD: HubBoard = {
  hub: hub("h1", "Yaba Hub"), expected: [item(EXPECTED)], at_hub: [item(HERE), item(HERE2)], incoming: [item(COMING)], for_collection: [item(COLLECT)], out_for_delivery: [],
};
const STOPPED = "Stopped. Keep it here until our support team has decided";
const at = (code: string) => item(code, { status: "in_transit", stage: "at_origin_hub", label: "At Yaba Hub" });
const hubs = vi.fn(async () => [hub("h1", "Yaba Hub"), hub("h2", "Ogui Hub", { city: "enugu", city_name: "Enugu", is_sample: true })]);
const hubBoard = vi.fn(async (_hub: string) => BOARD);
const receiveWaybill = vi.fn(async (_hub: string, code: string) => at(code));
const arriveWaybill = vi.fn(async (_hub: string, code: string) => item(code, { status: "in_transit", stage: "ready_for_collection", label: "Ready for collection" }));
const collectWaybill = vi.fn(async (_hub: string, code: string, _pin: string) => item(code, { status: "delivered", stage: "delivered", label: "Delivered" }));
const departWaybills = vi.fn(async (_hub: string, codes: string[], _trip: string) => ({ departed: codes, skipped: [] as { tracking_code: string; reason: string }[] }));
vi.mock("@/lib/api", () => ({ useApi: () => ({ admin: { hubs, hubBoard, receiveWaybill, arriveWaybill, collectWaybill, departWaybills } }) }));

const { default: HubsPage } = await import("./page");
async function show() {
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><HubsPage /></QueryClientProvider>);
  await screen.findByText("Expected here (1)");
}
const button = (name: string) => screen.getByRole<HTMLButtonElement>("button", { name });
const field = () => screen.getByLabelText<HTMLInputElement>("Tracking number");
const type = (value: string) => fireEvent.change(field(), { target: { value } });
const scan = (value: string) => { type(value); fireEvent.submit(field().form!); };
const said = () => screen.getAllByRole("status").map((box) => box.textContent).join("");

beforeEach(() => {
  window.localStorage.clear();
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("the hub's page", () => {
  it("takes a package in once, however the number was typed, and is ready for the next", async () => {
    await show();
    type("ycw 2222-2222");
    const press = button("Receive here");
    fireEvent.click(press);
    fireEvent.click(press);
    await waitFor(() => expect(said()).toBe(`${EXPECTED}At Yaba Hub`));
    expect(receiveWaybill.mock.calls).toEqual([["h1", EXPECTED]]);
    expect(field().value).toBe("");
    await waitFor(() => expect(hubBoard).toHaveBeenCalledTimes(2)); // the lists are read again
  });

  it("says calmly what to do with a package that was stopped or called off: it is no error", async () => {
    await show();
    receiveWaybill.mockResolvedValueOnce(item(EXPECTED, { status: "disputed", label: STOPPED }));
    scan(EXPECTED);
    const words = await screen.findByText(STOPPED);
    expect(words.className).toContain("text-2xl"); // large
    expect(words.closest('[role="status"]')).toBeTruthy();
    expect([screen.queryByRole("alert"), screen.queryByText("Something went wrong")]).toEqual([null, null]);
    const box = words.closest(".border-2")!.className;
    arriveWaybill.mockResolvedValueOnce(item(COMING, { status: "refunded", label: "Cancelled. Keep it here for the sender" }));
    fireEvent.click(button(`Arrived ${COMING}`)); // the same in a list
    expect((await screen.findByText("Cancelled. Keep it here for the sender")).closest(".border-2")!.className).toBe(box);
    expect(screen.queryByText(STOPPED)).toBeNull(); // that was the package before
    scan(HERE);
    const usual = (await screen.findByText("At Yaba Hub")).closest(".border-2")!.className;
    expect(usual).not.toBe(box); // and it looks different from one that goes on
  });

  it("is as calm about one that nobody brought back: the server refuses it, and says why", async () => {
    await show();
    const why = `Waybill ${COLLECT}: ${STOPPED}`;
    receiveWaybill.mockRejectedValueOnce(new ApiError(409, "invalid_transition", why));
    scan(COLLECT);
    expect((await screen.findByRole("alert")).textContent).toBe(why);
    expect(screen.getByText(why).className).toContain("text-2xl");
    fireEvent.click(button(`Hand over ${COLLECT}`));
    expect(screen.queryByRole("alert")).toBeNull();
    const dialog = within(screen.getByRole("dialog"));
    collectWaybill.mockRejectedValueOnce(new ApiError(409, "invalid_transition", why));
    fireEvent.change(dialog.getByLabelText("Collection code"), { target: { value: "1234" } });
    fireEvent.click(dialog.getByRole("button", { name: "Hand it over" }));
    expect((await dialog.findByRole("alert")).textContent).toBe(why);
    expect(screen.queryByText("Something went wrong")).toBeNull();
  });

  it("shows a real refusal as one, without the answer to the package before, also after a double press", async () => {
    await show();
    scan(EXPECTED);
    await screen.findByText("At Yaba Hub");
    receiveWaybill.mockRejectedValueOnce(new ApiError(422, "validation_failed", "This package is booked into Ogui Hub"));
    type(COMING);
    const press = button("Receive here");
    fireEvent.click(press);
    fireEvent.click(press);
    expect((await screen.findByRole("alert")).textContent).toContain("This package is booked into Ogui Hub");
    expect(receiveWaybill).toHaveBeenCalledTimes(2);
    expect(said()).toBe("");
    expect([field().value, field().selectionStart, field().selectionEnd]).toEqual([COMING, 0, COMING.length]); // the next scan writes over it
    scan(HERE);
    await waitFor(() => expect(said()).toBe(`${HERE}At Yaba Hub`));
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("does not send what is no tracking number", async () => {
    await show();
    receiveWaybill.mockRejectedValueOnce(new ApiError(422, "validation_failed", "This package is booked into Ogui Hub"));
    scan(EXPECTED);
    await screen.findByRole("alert");
    receiveWaybill.mockClear();
    scan("YCW123");
    expect(screen.getByRole("alert").textContent).toBe("Tracking numbers look like YCW followed by 8 letters and numbers."); // and nothing about the one before
    expect(field().getAttribute("aria-invalid")).toBe("true");
    fireEvent.click(button("Arrived here"));
    fireEvent.click(button("Hand over"));
    expect([receiveWaybill.mock.calls, arriveWaybill.mock.calls, screen.queryByRole("dialog")]).toEqual([[], [], null]);
    type("GMW22222222"); // from before the platform had its new name
    expect(field().getAttribute("aria-invalid")).toBeNull();
    fireEvent.click(button("Arrived here"));
    await waitFor(() => expect(arriveWaybill.mock.calls).toEqual([["h1", "GMW22222222"]]));
    expect(await screen.findByText("Ready for collection")).toBeTruthy();
  });

  it("keeps a number that somebody typed meanwhile", async () => {
    await show();
    type("YCW2222");
    fireEvent.click(button(`Receive ${EXPECTED}`));
    await screen.findByText("At Yaba Hub");
    expect(field().value).toBe("YCW2222");
  });

  it("hands a package over only with the code of whoever collects it", async () => {
    await show();
    fireEvent.click(button(`Hand over ${COLLECT}`));
    const dialog = screen.getByRole("dialog", { name: `Hand over ${COLLECT}` });
    const code = within(dialog).getByLabelText<HTMLInputElement>("Collection code");
    const give = within(dialog).getByRole<HTMLButtonElement>("button", { name: "Hand it over" });
    fireEvent.change(code, { target: { value: "12 3" } });
    expect([code.value, give.disabled]).toEqual(["123", true]);
    fireEvent.submit(code.form!);
    expect(collectWaybill).not.toHaveBeenCalled();
    fireEvent.change(code, { target: { value: "12345" } });
    expect(code.value).toBe("1234");
    collectWaybill.mockRejectedValueOnce(new ApiError(422, "wrong_code", "That code is not right. Ask the person who receives it to read it out again"));
    fireEvent.submit(code.form!);
    fireEvent.submit(code.form!);
    expect(await within(dialog).findByText(/^That code is not right/)).toBeTruthy();
    expect(collectWaybill).toHaveBeenCalledTimes(1);
    fireEvent.change(code, { target: { value: "4321" } });
    fireEvent.submit(code.form!);
    await waitFor(() => expect(said()).toBe(`${COLLECT}Delivered`));
    expect(collectWaybill.mock.calls.at(-1)).toEqual(["h1", COLLECT, "4321"]);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("does nothing when somebody closes that question", async () => {
    await show();
    type(COLLECT);
    fireEvent.click(button("Hand over"));
    fireEvent.click(button("Cancel"));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect([collectWaybill.mock.calls, screen.queryByRole("alert"), field().value]).toEqual([[], null, COLLECT]);
  });

  it("sends a load, and says of every package that did not go why", async () => {
    await show();
    expect(button("Mark departed").disabled).toBe(true);
    fireEvent.click(screen.getByRole("checkbox", { name: `Select ${HERE}` }));
    fireEvent.click(screen.getByRole("checkbox", { name: `Select ${HERE2}` }));
    expect(button("Mark 2 packages departed").disabled).toBe(true); // which trip?
    fireEvent.change(screen.getByLabelText("Carrier trip or manifest number"), { target: { value: " PMT-104 " } });
    departWaybills.mockResolvedValueOnce({ departed: [HERE], skipped: [{ tracking_code: HERE2, reason: STOPPED }] });
    const press = button("Mark 2 packages departed");
    fireEvent.click(press);
    fireEvent.click(press);
    await waitFor(() => expect(said()).toBe(`1 package departedThese did not go with it:${HERE2} ${STOPPED}`));
    expect(departWaybills.mock.calls).toEqual([["h1", [HERE, HERE2], "PMT-104"]]);
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getAllByRole<HTMLInputElement>("checkbox").some((box) => box.checked)).toBe(false);
    fireEvent.click(screen.getByRole("checkbox", { name: `Select ${HERE}` }));
    fireEvent.change(screen.getByLabelText("Carrier trip or manifest number"), { target: { value: "PMT-105" } });
    departWaybills.mockRejectedValueOnce(new ApiError(503, "unavailable", "The server is busy"));
    fireEvent.click(button("Mark 1 package departed"));
    expect((await screen.findByRole("alert")).textContent).toContain("The server is busy");
    expect(said()).toBe("");
  });

  it("shows the board of another hub, and says that a sample is one", async () => {
    await show();
    expect(screen.queryByText(/^This is a sample hub/)).toBeNull();
    fireEvent.change(screen.getByLabelText("Hub"), { target: { value: "h2" } });
    expect(await screen.findByText(/^This is a sample hub/)).toBeTruthy();
    await waitFor(() => expect(hubBoard.mock.calls.at(-1)).toEqual(["h2"]));
    expect(within(screen.getByText("On the way here (1)").parentElement!).getByText("Not known")).toBeTruthy(); // the trip
  });

  it("starts at the hub that was chosen here last, as long as there is one", async () => {
    await show();
    fireEvent.change(screen.getByLabelText("Hub"), { target: { value: "h2" } });
    await waitFor(() => expect(hubBoard.mock.calls.at(-1)).toEqual(["h2"]));
    cleanup();
    hubBoard.mockClear();
    await show();
    expect([screen.getByLabelText<HTMLSelectElement>("Hub").value, hubBoard.mock.calls]).toEqual(["h2", [["h2"]]]);
    cleanup();
    hubs.mockResolvedValueOnce([hub("h1", "Yaba Hub")]); // it was closed meanwhile
    await show();
    expect(screen.getByLabelText<HTMLSelectElement>("Hub").value).toBe("h1");
  });

  it("can be asked for again when the hubs or their lists could not be read", async () => {
    hubs.mockRejectedValueOnce(new ApiError(503, "unavailable", "The hubs are not there"));
    hubBoard.mockRejectedValueOnce(new ApiError(503, "unavailable", "The lists are not there"));
    render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><HubsPage /></QueryClientProvider>);
    expect(await screen.findByText("The hubs are not there")).toBeTruthy();
    fireEvent.click(button("Try again"));
    expect(await screen.findByText("The lists are not there")).toBeTruthy();
    expect(field()).toBeTruthy(); // a package can be scanned all the same
    fireEvent.click(button("Try again"));
    expect(await screen.findByText("Expected here (1)")).toBeTruthy();
  });
});
