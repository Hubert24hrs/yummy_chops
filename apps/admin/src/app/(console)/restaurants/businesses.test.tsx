import { ApiError, type Application, type Business, type Restaurant } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

const branch = (over: Partial<Restaurant>): Restaurant => ({
  id: "r-main", vertical: "food", name: "Ofada Hub", slug: "ofada-hub", description: "", cuisines: [], area: "Ikeja", address: "1 Allen Avenue",
  location: { lat: 6.6018, lng: 3.3515 }, rating: 0, rating_count: 0, avg_prep_minutes: 20, opening_hours: {} as Restaurant["opening_hours"],
  is_accepting_orders: true, status: "active", min_order_kobo: 0, supports_delivery: true, supports_pickup: true, image_url: null,
  cover_url: null, owner_uid: "owner-1", commission_bps: null, phone: null, business_id: "YCB-7KQ2MX", branch_name: "Ikeja", ...over,
});
const BUSINESS: Business = {
  id: "YCB-7KQ2MX", name: "Ofada Hub", owner_uid: "owner-1", vertical: "food", phone: "+2348022222222", email: "hello@ofadahub.ng",
  main_restaurant_id: "r-main", settlement_bank_code: "058", settlement_bank_name: "Guaranty Trust Bank", settlement_account_name: "OFADA HUB LTD",
  settlement_account_last4: "6789", created_at: "2026-11-24T10:00:00Z", bank_connected: true,
  branches: [
    { restaurant_id: "r-main", branch_name: "Ikeja", address: "1 Allen Avenue", area: "Ikeja", location: { lat: 6.6018, lng: 3.3515 },
      manager_phone: null, main: true, status: "active", is_accepting_orders: true },
    { restaurant_id: "r-lekki", branch_name: "Lekki", address: "5 Admiralty Way", area: "Lekki Phase 1", location: { lat: 6.4478, lng: 3.4723 },
      manager_phone: "+2348033333333", main: false, status: "pending", is_accepting_orders: false },
  ],
};
const APPLICATION: Application = {
  id: "app-1", type: "restaurant", applicant_uid: "cust-2", status: "submitted", submitted_at: "2026-11-24T09:00:00Z",
  decided_at: null, decision_reason: null, created_entity_id: null, document_paths: [],
  data: {
    business_name: "Ofada Hub", vertical: "food", email: "hello@ofadahub.ng", address: "1 Allen Avenue", area: "Ikeja",
    location: { lat: 6.6018, lng: 3.3515 },
    branches: [
      { address: "5 Admiralty Way", area: "Lekki Phase 1", location: { lat: 6.4478, lng: 3.4723 } },
      { address: "12 Ogui Road", area: "Enugu", location: { lat: 6.4402, lng: 7.4943 }, manager_phone: "+2348033333333" },
    ],
  },
};

let permissions = ["restaurants:manage", "config:write"];
const SHOPS = [branch({}), branch({ id: "r-lekki", area: "Lekki Phase 1", branch_name: "Lekki", status: "pending" }), branch({ id: "r-solo", name: "Suya Lane", business_id: null, branch_name: null })];
let shops = SHOPS;
const api = {
  me: { get: vi.fn(async () => ({ permissions })) },
  admin: {
    setCommission: vi.fn(async (_id: string, _bps: number | null, _reason: string) => undefined),
    restaurants: vi.fn(async () => shops),
    setRestaurantStatus: vi.fn(async (_id: string, _status: string, _reason: string): Promise<void> => undefined),
    businesses: vi.fn(async () => [BUSINESS]),
    applications: vi.fn(async (_status?: string) => [APPLICATION]),
    decideApplication: vi.fn(async (_id: string, _approve: boolean, _reason?: string) => ({})),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));

const { default: RestaurantsPage } = await import("./page");
const { default: ApplicationsPage } = await import("../applications/page");

function show(page: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}>{page}</QueryClientProvider>);
  return qc;
}

beforeEach(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
  shops = SHOPS;
});
afterEach(cleanup);

describe("a shop's own commission", () => {
  afterEach(() => { vi.clearAllMocks(); permissions = ["restaurants:manage", "config:write"]; });
  /** Opens the question about it, and returns what is in that. */
  async function ask(shop: string) {
    fireEvent.click(await screen.findByRole("button", { name: `Change: the commission of ${shop}` }));
    const box = within(screen.getByRole("dialog"));
    return {
      box, percent: box.getByLabelText<HTMLInputElement>("Commission (%)"), send: box.getByRole<HTMLButtonElement>("button", { name: "Change it" }),
      type: (percent: string, reason: string) => {
        fireEvent.change(box.getByLabelText("Commission (%)"), { target: { value: percent } });
        fireEvent.change(box.getByLabelText("Reason (required)"), { target: { value: reason } });
      },
    };
  }

  it("is typed in percent by an administrator; empty goes back to the standard one", async () => {
    shops = SHOPS.map((shop) => (shop.business_id ? { ...shop, commission_bps: 800 } : shop));
    show(<RestaurantsPage />);
    const solo = await ask("Suya Lane");
    expect([solo.percent.value, solo.send.disabled]).toEqual(["", true]);
    expect(solo.box.getByText("It counts, for orders from now on.")).toBeTruthy();
    solo.type("12,5", "Agreed for the first year");
    fireEvent.click(solo.send);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.admin.setCommission.mock.calls).toEqual([["r-solo", 1250, "Agreed for the first year"]]);
    const lekki = await ask("Ofada Hub, Lekki branch");
    expect(lekki.percent.value).toBe("8");
    expect(lekki.box.getByText("It counts for all branches of Ofada Hub, for orders from now on.")).toBeTruthy();
    lekki.type("", "The first year is over");
    fireEvent.click(lekki.send);
    await waitFor(() => expect(api.admin.setCommission).toHaveBeenLastCalledWith("r-lekki", null, "The first year is over"));
  });

  it("must be a number that can be right; a refusal is said beside the shop, and changing one's mind is no error", async () => {
    show(<RestaurantsPage />);
    const { box, type, send } = await ask("Suya Lane");
    for (const wrong of ["150", "-1", "ten"]) {
      type(wrong, "Agreed for the first year");
      expect(box.getByRole("alert").textContent).toBe("A commission is a number from 0 to 50.");
      expect(send.disabled).toBe(true);
    }
    fireEvent.click(box.getByRole("button", { name: "Cancel" }));
    expect([screen.queryByRole("dialog"), screen.queryByRole("alert")]).toEqual([null, null]);
    const again = await ask("Suya Lane");
    expect(again.percent.value).toBe(""); // not what was wrong before
    again.type("10", "Agreed for the first year");
    api.admin.setCommission.mockRejectedValueOnce(new ApiError(409, "conflict", "This shop is closed for good"));
    fireEvent.click(again.send);
    expect(await again.box.findByText("This shop is closed for good")).toBeTruthy();
    fireEvent.click(again.box.getByRole("button", { name: "Cancel" }));
    expect(within(screen.getByRole("link", { name: "Suya Lane" }).closest("tr")!).getByText("This shop is closed for good")).toBeTruthy();
    expect(api.admin.setCommission).toHaveBeenCalledTimes(1);
  });

  it("is only read by colleagues", async () => {
    permissions = ["restaurants:manage"];
    shops = [branch({ id: "r-solo", name: "Suya Lane", business_id: null, branch_name: null, commission_bps: 1250 })];
    show(<RestaurantsPage />);
    expect(await screen.findByText("12.5%")).toBeTruthy();
    await act(async () => { await api.me.get.mock.results.at(-1)!.value; }); // what the role allows is known now
    expect(screen.queryByRole("button", { name: /^Change/ })).toBeNull();
  });
});

describe("how the shops are doing, side by side (ADR-0043)", () => {
  afterEach(() => { vi.clearAllMocks(); });
  const at = "2026-12-26T02:00:00Z";
  const cells = (name: string) => within(screen.getByRole("link", { name }).closest("tr")!).getAllByRole("cell").map((td) => td.textContent);
  const names = () => screen.getAllByRole("link").map((link) => link.textContent);

  it("has the score and the figures of last night, leads to each shop, and puts the weakest first when asked to", async () => {
    shops = [
      branch({ id: "a", name: "Ada's Kitchen", rating: 4.61, rating_count: 12, reliability: { score: 91, orders: 40, acceptance_rate: 0.97, late_rate: 0.04, correct_rate: 0.99, complaints: 0, at } }),
      branch({ id: "b", name: "Zuma Pharmacy", vertical: "pharmacy", rating: 4.9, rating_count: 3, reliability: { score: null, orders: 4, acceptance_rate: 1, late_rate: null, correct_rate: null, complaints: 1, at } }),
      branch({ id: "c", name: "Mama Put", reliability: { score: 48, orders: 25, acceptance_rate: 0.6, late_rate: 0.31, correct_rate: 0.8, complaints: 5, at } }),
      branch({ id: "d", name: "New Shop", reliability: null, is_accepting_orders: false }),
      branch({ id: "e", name: "Bukka", reliability: { score: 91, orders: 14, at } }), // from an older server
    ].map((shop) => ({ ...shop, business_id: null, branch_name: null }));
    show(<RestaurantsPage />);
    expect((await screen.findByRole("link", { name: "Mama Put" })).getAttribute("href")).toBe("/restaurants/c");
    expect(cells("Mama Put").slice(2, 8)).toEqual(["48", "60%", "31%", "80%", "5", "—"]);
    expect(cells("Ada's Kitchen").slice(2, 8)).toEqual(["91", "97%", "4%", "99%", "0", "4.6 (12)"]);
    expect(cells("Zuma Pharmacy").slice(2, 7)).toEqual(["Not enough orders yet", "100%", "—", "—", "1"]);
    expect(cells("New Shop").slice(2, 7)).toEqual(["No data yet", "—", "—", "—", "—"]);
    expect([cells("New Shop"), cells("Bukka")].map((row) => row[1])).toEqual(["ActiveNot taking orders", "ActiveTaking orders"]);
    expect(names()).toEqual(["Ada's Kitchen", "Bukka", "Mama Put", "New Shop", "Zuma Pharmacy"]);
    const sort = (by: string) => { fireEvent.change(screen.getByLabelText("Sort by"), { target: { value: within(screen.getByLabelText("Sort by")).getByRole<HTMLOptionElement>("option", { name: by }).value } }); return names(); };
    // The same score: by name. Those without one come last.
    expect(sort("Lowest score first")).toEqual(["Mama Put", "Ada's Kitchen", "Bukka", "New Shop", "Zuma Pharmacy"]);
    expect(sort("Most often late first")).toEqual(["Mama Put", "Ada's Kitchen", "Bukka", "New Shop", "Zuma Pharmacy"]);
    expect(sort("Fewest orders taken first")).toEqual(["Mama Put", "Ada's Kitchen", "Zuma Pharmacy", "Bukka", "New Shop"]);
    expect(sort("Most complaints first")).toEqual(["Mama Put", "Zuma Pharmacy", "Ada's Kitchen", "Bukka", "New Shop"]);
    expect(sort("Lowest rating first")).toEqual(["Ada's Kitchen", "Zuma Pharmacy", "Bukka", "Mama Put", "New Shop"]);
  });

  it("suspends a shop, and activates one, for a reason; then the list and the businesses are read again", async () => {
    show(<RestaurantsPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Suspend: Suya Lane" }));
    const box = within(screen.getByRole("dialog", { name: "Suspend Suya Lane?" }));
    fireEvent.change(box.getByLabelText("Reason (required)"), { target: { value: "Nobody answers the phone" } });
    api.admin.setRestaurantStatus.mockImplementationOnce(async () => { shops = SHOPS.map((shop) => (shop.id === "r-solo" ? { ...shop, status: "suspended" } : shop)); });
    fireEvent.click(box.getByRole("button", { name: "Suspend it" }));
    expect(await screen.findByRole("button", { name: "Activate: Suya Lane" })).toBeTruthy();
    expect(screen.getByText("Suspended")).toBeTruthy();
    expect(api.admin.setRestaurantStatus.mock.calls).toEqual([["r-solo", "suspended", "Nobody answers the phone"]]);
    await waitFor(() => expect(api.admin.businesses).toHaveBeenCalledTimes(2));

    // Two branches of a business have the same name: which one it is, is said too.
    expect(screen.getByRole("link", { name: "Ofada Hub, Lekki branch" }).getAttribute("href")).toBe("/restaurants/r-lekki");
    fireEvent.click(screen.getByRole("button", { name: "Activate: Ofada Hub, Lekki branch" }));
    expect(within(screen.getByRole("dialog", { name: "Activate Ofada Hub, Lekki branch?" })).getByText(/^A new shop also opens by itself/)).toBeTruthy();
    expect(screen.getByText("Not open yet")).toBeTruthy();
  });

  it("can be asked for again when it can't be read", async () => {
    api.admin.restaurants.mockRejectedValueOnce(new ApiError(503, "unavailable", "The shops are not there right now"));
    show(<RestaurantsPage />);
    expect(await screen.findByText("The shops are not there right now")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("link", { name: "Suya Lane" })).toBeTruthy();
  });
});

describe("businesses in the Command Centre (ADR-0028)", () => {
  it("shows each shop's business and branch, and every business with its branches and bank", async () => {
    show(<RestaurantsPage />);
    const lekki = (await screen.findAllByText("Lekki branch"))[0]!.closest("tr")!;
    expect([within(lekki).getByText("YCB-7KQ2MX"), within(lekki).getByText("Lekki Phase 1")]).toHaveLength(2);
    const businesses = screen.getByRole("heading", { name: "Businesses" }).nextElementSibling as HTMLElement;
    const row = within(businesses).getByText("Ofada Hub").closest("tr")!;
    expect(within(row).getByText("1 taking orders")).toBeTruthy();
    expect(within(row).getByText("Bank connected")).toBeTruthy();
    expect(within(row).getByText("Guaranty Trust Bank · ending 6789")).toBeTruthy();
  });

  it("lists the branch addresses a business signed up with", async () => {
    show(<ApplicationsPage />);
    const branches = await screen.findByText(/5 Admiralty Way, Lekki Phase 1/);
    expect(branches.textContent).toBe("5 Admiralty Way, Lekki Phase 1\n12 Ogui Road, Enugu, +2348033333333");
    expect(screen.queryByText(/object Object/)).toBeNull();
  });
});

describe("deciding about an application", () => {
  afterEach(() => { vi.clearAllMocks(); });
  const OTHER: Application = { ...APPLICATION, id: "app-2", type: "rider", data: { full_name: "Musa Bello", city: "Lagos" } };
  const press = (name: string) => screen.getByRole<HTMLButtonElement>("button", { name });

  it("is done once, for one at a time, with the reason next to it", async () => {
    api.admin.applications.mockResolvedValueOnce([APPLICATION, OTHER]);
    show(<ApplicationsPage />);
    const approve = await screen.findByRole<HTMLButtonElement>("button", { name: "Approve: Ofada Hub" });
    const all = [approve, press("Reject: Ofada Hub"), press("Approve: Musa Bello"), press("Reject: Musa Bello")];
    fireEvent.change(screen.getAllByLabelText("Reason (the applicant can read it)")[0]!, { target: { value: "Welcome" } });
    let done!: (answer: object) => void;
    api.admin.decideApplication.mockImplementationOnce(() => new Promise((answer) => { done = answer; }));
    api.admin.applications.mockResolvedValueOnce([OTHER]);
    for (const button of all) fireEvent.click(button); // at the same moment: only the first one counts
    await waitFor(() => expect(all.map((b) => b.disabled)).toEqual([true, true, true, true]));
    expect(all.map((b) => b.getAttribute("aria-busy"))).toEqual(["true", null, null, null]); // the one that was pressed
    done({});
    await waitFor(() => expect(screen.queryByText("Ofada Hub")).toBeNull());
    expect(api.admin.decideApplication.mock.calls).toEqual([["app-1", true, "Welcome"]]);
    expect(press("Approve: Musa Bello").disabled).toBe(false);
  });

  it("shows the server's words and the new list when a colleague was faster", async () => {
    show(<ApplicationsPage />);
    const reject = await screen.findByRole("button", { name: "Reject: Ofada Hub" });
    api.admin.decideApplication.mockRejectedValueOnce(new ApiError(422, "validation_failed", "This application is already approved"));
    api.admin.applications.mockResolvedValueOnce([]);
    fireEvent.click(reject);
    expect(await screen.findByText("This application is already approved")).toBeTruthy();
    expect(screen.getByText("Queue is clear")).toBeTruthy();
  });

  it("says why the list can't be read, not that nobody waits, and keeps it when a later look fails", async () => {
    api.admin.applications.mockRejectedValueOnce(new ApiError(503, "unavailable", "The list is not there right now"));
    const qc = show(<ApplicationsPage />);
    expect(await screen.findByText("The list is not there right now")).toBeTruthy();
    expect(screen.queryByText("Queue is clear")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("button", { name: "Approve: Ofada Hub" })).toBeTruthy();
    api.admin.applications.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    await act(() => qc.refetchQueries({ queryKey: ["applications"] }));
    expect((await screen.findByRole("status")).textContent).toBe("This list can't be checked right now. Trying again…");
    expect(press("Approve: Ofada Hub")).toBeTruthy();
  });

  it("speaks of documents only when some came with it, and says that nobody can open them here", async () => {
    const speaks = () => screen.queryAllByText(/document/i).map((line) => line.textContent);
    for (const [document_paths, words] of [
      [[], []], [["a/1.pdf"], ["1 document came with it. It can't be opened here yet."]], [["a/1.pdf", "a/2.pdf"], ["2 documents came with it. They can't be opened here yet."]],
    ] as const) {
      api.admin.applications.mockResolvedValueOnce([{ ...APPLICATION, document_paths: [...document_paths] }]);
      show(<ApplicationsPage />);
      expect(await screen.findByText(/^Submitted .*[AP]M$/)).toBeTruthy(); // and nothing after the time
      expect(speaks()).toEqual(words);
      cleanup();
    }
  });

  it("has words for what was asked, and leaves out what nobody answered", async () => {
    const { location } = APPLICATION.data;
    api.admin.applications.mockResolvedValueOnce([
      { ...APPLICATION, data: { business_name: "Good Health", vertical: "pharmacy", location, area: "Yaba", cac_number: "RC1234567", pcn_licence_number: "PCN-1234", cuisines: ["Pain relief", "Vitamins"],
        email: null, branches: [], bank_name: "", bank_account_last4: null, document_paths: [] } },
      { ...APPLICATION, id: "app-3", data: { business_name: "Mama Demo", cuisines: ["Nigerian"], bank_account_last4: "6789" } }, // before there were other kinds
      { ...OTHER, data: { full_name: "Musa Bello", phone: "+2348011112222", vehicle: "motorcycle", plate_number: null, city: "Lagos" } },
    ]);
    show(<ApplicationsPage />);
    expect(await screen.findByRole("heading", { name: "Applications" })).toBeTruthy();
    await screen.findByText("Good Health");
    expect([...document.querySelectorAll("dl")].map((list) => [...list.children].map((line) => line.textContent))).toEqual([
      ["Kind of businessPharmacy", "PCN premises licencePCN-1234", "CAC numberRC1234567", "What they sellPain relief, Vitamins", "AreaYaba"],
      ["CuisinesNigerian", "Bank account (last 4)6789"],
      ["WhatsApp number+2348011112222", "CityLagos", "VehicleMotorcycle"],
    ]);
  });

  it("shows every answer whole, and in words what was decided", async () => {
    const long = `${"Every day from seven in the morning until the last customer has gone ".repeat(3)}home`;
    api.admin.applications.mockResolvedValueOnce([
      { ...APPLICATION, data: { ...APPLICATION.data, about: long }, status: "rejected", decided_at: "2026-11-25T09:00:00Z", decision_reason: "The address is a private home" },
    ]);
    show(<ApplicationsPage />);
    expect((await screen.findByText(long)).className).not.toContain("truncate"); // nobody can decide about what is cut off
    expect([screen.getByText("Rejected", { selector: "span" }), screen.getByText("The address is a private home")]).toHaveLength(2);
    expect(screen.queryByRole("button")).toBeNull();
  });
});
