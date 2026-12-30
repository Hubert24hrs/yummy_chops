import { formatDayLabel, lagosDay } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 });

/** The shop's settings (audit of 24 December 2026): what the owner is typing is never thrown away. */
const shop = {
  id: "r-main", name: "Mama Put", description: "Home cooking", avg_prep_minutes: 20, supports_pickup: true, supports_delivery: true,
  opening_hours: {
    timezone: "Africa/Lagos", closed_dates: ["2099-12-25"],
    weekly: { "0": [{ open: "09:00", close: "14:00" }, { open: "17:00", close: "22:00" }] } as Record<string, { open: string; close: string }[]>,
  },
};
const api = { partner: { menu: vi.fn(async (): Promise<object> => ({ restaurant: { ...shop }, categories: [], items: [], option_groups: [] })), settings: vi.fn(async (_rid: string, _body: Record<string, unknown>) => shop) } };
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("./location-card", () => ({ LocationCard: () => null }));

const { default: SettingsPage } = await import("./page");
const known = <T,>(value: T) => Object.assign(Promise.resolve(value), { status: "fulfilled", value });

function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(<QueryClientProvider client={qc}><Suspense fallback={<p>Loading</p>}><SettingsPage params={known({ rid: "r-main" })} /></Suspense></QueryClientProvider>);
  return qc;
}

beforeEach(() => vi.clearAllMocks());
afterEach(cleanup);

describe("shop settings", () => {
  it("keeps what is being typed when the page reads the shop again", async () => {
    const qc = show();
    fireEvent.change(await screen.findByLabelText("Description"), { target: { value: "Home cooking since 1998" } });
    // Someone else changed the shop (or the window got the focus back): the page reads it again.
    api.partner.menu.mockResolvedValueOnce({ restaurant: { ...shop, avg_prep_minutes: 25 }, categories: [], items: [], option_groups: [] });
    await qc.invalidateQueries({ queryKey: ["menu", "r-main"] });
    await waitFor(() => expect(api.partner.menu).toHaveBeenCalledTimes(2));
    await new Promise((done) => setTimeout(done, 20));
    expect((screen.getByLabelText("Description") as HTMLInputElement).value).toBe("Home cooking since 1998");
  });

  it("keeps a second opening time on the same day, which the form does not show", async () => {
    show();
    fireEvent.change(await screen.findByLabelText("Monday closing time"), { target: { value: "15:00" } });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(api.partner.settings).toHaveBeenCalled());
    expect(api.partner.settings.mock.calls[0]![1]).toMatchObject({
      opening_hours: { closed_dates: ["2099-12-25"], weekly: { "0": [{ open: "09:00", close: "15:00" }, { open: "17:00", close: "22:00" }] } },
    });
  });

  it("keeps how dear the shop is, and changes it once however often it is saved", async () => {
    api.partner.menu.mockResolvedValueOnce({ restaurant: { ...shop, price_level: 2 }, categories: [], items: [], option_groups: [] });
    show();
    const level = await screen.findByRole("combobox", { name: "Price level" }) as HTMLSelectElement;
    expect([...level.options].map((o) => o.text)).toEqual(["₦ · Low prices", "₦₦ · Average prices", "₦₦₦ · Higher prices", "₦₦₦₦ · Top prices"]);
    expect(level.value).toBe("2");
    fireEvent.change(level, { target: { value: "4" } });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Saved")).toBeTruthy();
    expect(api.partner.settings).toHaveBeenCalledTimes(1);
    expect(api.partner.settings.mock.calls[0]![1]).toMatchObject({ price_level: 4 });
  });

  it("leaves the price level alone when the server does not tell it, and shows why something can't be saved", async () => {
    show();
    await screen.findByLabelText("Description");
    expect(screen.queryByLabelText("Price level")).toBeNull();
    api.partner.settings.mockRejectedValueOnce(new Error("Keep the description under 500 characters"));
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Keep the description under 500 characters")).toBeTruthy();
    expect(JSON.parse(JSON.stringify(api.partner.settings.mock.calls[0]![1]))).not.toHaveProperty("price_level");
    expect(screen.queryByText("Saved")).toBeNull();
  });

  const save = () => fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  const sent = () => api.partner.settings.mock.calls.at(-1)![1] as { opening_hours: { closed_dates: string[] } };

  it("sends nothing that can't be right, says so beside the field, and goes to the first one", async () => {
    show();
    const opens = await screen.findByLabelText("Monday opening time");
    const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
    fireEvent.click(screen.getByRole("switch", { name: "Sunday: Closed" }));
    type("Monday opening time", "");
    type("Sunday closing time", "");
    type("Average preparation time (minutes)", "0");
    fireEvent.click(screen.getByRole("switch", { name: "Delivery" }));
    fireEvent.click(screen.getByRole("switch", { name: "Pickup" }));
    expect(screen.queryByRole("alert")).toBeNull(); // not while somebody still types
    save();
    const wrong = () => screen.queryAllByRole("alert").map((alert) => alert.textContent);
    expect(wrong()).toEqual([
      "Give Monday an opening time", "Give Sunday a closing time", "Give a preparation time from 1 to 180 minutes",
      "Keep delivery or pickup on. To stop orders for a while, pause your shop.",
    ]);
    expect(document.activeElement).toBe(opens);

    type("Monday opening time", "08:00");
    fireEvent.click(screen.getByRole("switch", { name: "Sunday: Open" })); // a closed day needs no times
    fireEvent.click(screen.getByRole("switch", { name: "Pickup" }));
    for (const minutes of ["181", "7.5", ""]) {
      type("Average preparation time (minutes)", minutes);
      expect(wrong()).toEqual(["Give a preparation time from 1 to 180 minutes"]);
    }
    save();
    expect(api.partner.settings).not.toHaveBeenCalled();
    type("Average preparation time (minutes)", "180");
    save();
    await waitFor(() => expect(sent()).toMatchObject({ avg_prep_minutes: 180, supports_delivery: false, supports_pickup: true, opening_hours: { weekly: { "0": [{ open: "08:00" }, {}] } } }));
    expect(wrong()).toEqual([]);
  });

  it("closes the shop on single days", async () => {
    api.partner.menu.mockResolvedValueOnce({
      restaurant: { ...shop, opening_hours: { ...shop.opening_hours, closed_dates: ["2099-12-25", "2020-01-01", "2099-12-25"] } }, categories: [], items: [], option_groups: [],
    });
    show();
    const list = () => within(screen.getByRole("list", { name: "Days you are closed" })).getAllByRole("listitem").map((li) => li.textContent);
    const choose = (day: string) => fireEvent.change(screen.getByLabelText("Days you are closed", { selector: "input" }), { target: { value: day } });
    const add = () => fireEvent.click(screen.getByRole("button", { name: "Add" }));
    await screen.findByRole("button", { name: "Remove 25 Dec" });
    expect(list()).toEqual(["25 DecRemove"]); // once, and not the one that is long over
    const soon = lagosDay(new Date(), 30);
    for (let i = 0; i < 2; i++) {
      choose(soon);
      add();
    }
    expect(list()).toEqual([`${formatDayLabel(soon)}Remove`, "25 DecRemove"]);

    choose(lagosDay(new Date(), 31)); // chosen, but not added: it must not get lost without a word
    save();
    expect(screen.getByRole("alert").textContent).toBe("Press Add to keep this day, or empty the field");
    choose(lagosDay(new Date(), -1));
    add();
    expect(screen.getByRole("alert").textContent).toBe("Choose a day within the next 12 months");
    expect(api.partner.settings).not.toHaveBeenCalled();
    choose("");
    fireEvent.click(screen.getByRole("button", { name: "Remove 25 Dec" }));
    save();
    await waitFor(() => expect(sent().opening_hours.closed_dates).toEqual([soon]));
  });

  it("says Saved only for as long as nothing else was changed", async () => {
    show();
    fireEvent.change(await screen.findByLabelText("Description"), { target: { value: "Home cooking since 1998" } });
    save();
    expect(await screen.findByText("Saved")).toBeTruthy();
    fireEvent.click(screen.getByRole("switch", { name: "Pickup" }));
    expect(screen.queryByText("Saved")).toBeNull();
    save();
    expect(await screen.findByText("Saved")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Days you are closed", { selector: "input" }), { target: { value: lagosDay(new Date(), 3) } });
    expect(screen.queryByText("Saved")).toBeNull();
  });

  it("writes times as the rest of the site does", async () => {
    show();
    expect(await screen.findByText("and 5:00 PM to 10:00 PM")).toBeTruthy(); // Monday's second opening time
    expect(screen.getByText(/for example from 4:00 PM to 2:00 AM\./)).toBeTruthy();
  });

  it("says what went wrong and offers to try again, instead of loading for ever", async () => {
    api.partner.menu.mockRejectedValueOnce(new Error("We couldn't reach Yummy Chops"));
    show();
    expect(await screen.findByText("We couldn't reach Yummy Chops")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /try again/i }));
    expect(await screen.findByLabelText("Description")).toBeTruthy();
  });
});
