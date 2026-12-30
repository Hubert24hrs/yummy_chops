import { ApiError, type MenuImportResult, type MenuItem, type OptionGroup } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { Suspense } from "react";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 });

const ITEM: MenuItem = {
  id: "i1", restaurant_id: "r-main", category_id: "c1", name: "Ofada rice", description: "With ayamase", price_kobo: 350_000,
  image_url: "https://storage.googleapis.com/demo/public/restaurants/r-main/ofada.jpg", kind: "main", tags: ["rice"], dietary: [],
  allergens: [], serves: 1, spice_level: 2, is_available: true, is_active: true, popularity: 5, option_group_ids: ["g1"],
  prep_minutes: 25, position: 3,
};
type Group = Omit<OptionGroup, "id" | "restaurant_id">;
const PROTEIN: OptionGroup = {
  id: "g-protein", restaurant_id: "r-main", name: "Protein", min_select: 1, max_select: 2, choices: [
    { id: "chicken", name: "Chicken", price_delta_kobo: 0, is_available: true }, { id: "fish", name: "Fried fish", price_delta_kobo: 50_000, is_available: true },
  ],
};
/** What the server has now. A test changes it, as the server would. */
let shop: { id: string; vertical: string; business_id?: string };
let role = "owner";
let items: MenuItem[];
let groups: OptionGroup[];
const change = (id: string, to: Partial<MenuItem>) => { items = items.map((i) => (i.id === id ? { ...i, ...to } : i)); };
const api = {
  partner: {
    menu: vi.fn(async () => ({ restaurant: shop, categories: [{ id: "c1", name: "Mains", position: 0 }], items, option_groups: groups })),
    restaurants: vi.fn(async () => [{ role, restaurant: shop }]),
    updateItem: vi.fn(async (_rid: string, _id: string, _body: Record<string, unknown>) => ITEM),
    createItem: vi.fn(async (_rid: string, _body: Record<string, unknown>) => ITEM),
    deleteItem: vi.fn(async (_rid: string, _id: string) => undefined),
    setAvailability: vi.fn(async (_rid: string, _id: string, _available: boolean, _until?: "changed" | "today"): Promise<unknown> => ({})),
    setChoiceAvailability: vi.fn(async (_rid: string, _group: string, _choice: string, _available: boolean, _until?: "changed" | "today") => PROTEIN),
    setStock: vi.fn(async (_rid: string, _id: string, _left: number | null): Promise<unknown> => ({})),
    createOptionGroup: vi.fn(async (_rid: string, _group: Group): Promise<unknown> => ({})),
    updateOptionGroup: vi.fn(async (_rid: string, _id: string, _group: Group) => PROTEIN),
    setItemPhoto: vi.fn(async (_rid: string, _id: string, _data: string) => ({ ...ITEM, image_url: "https://api.test/v1/media/public/restaurants/r-main/items/i1-abc.jpg" })),
    removeItemPhoto: vi.fn(async () => ({ ...ITEM, image_url: null })),
    importMenu: vi.fn(async (_rid: string, _csv: string, apply: boolean): Promise<MenuImportResult> => ({
      applied: apply, created: 1, updated: 1, unchanged: 0, errors: 0, new_categories: ["Drinks"],
      rows: [
        { row: 2, name: "Table water", category: "Drinks", price_kobo: 230_000, action: "create", error: null, changes: [] },
        { row: 3, name: "Ofada rice", category: "Mains", price_kobo: 400_000, action: "update", error: null, changes: ["price"] },
      ],
    })),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("@/lib/photo", async (orig) => ({ ...(await orig<typeof import("@/lib/photo")>()), shrinkPhoto: vi.fn(async () => "data:image/jpeg;base64,AAAA") }));

const { default: MenuPage } = await import("./page");
const known = <T,>(value: T) => Object.assign(Promise.resolve(value), { status: "fulfilled", value });

beforeAll(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
});
beforeEach(() => {
  shop = { id: "r-main", vertical: "food" };
  items = [ITEM];
  groups = [];
  role = "owner";
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <Suspense fallback={<p>Loading</p>}><MenuPage params={known({ rid: "r-main" })} /></Suspense>
    </QueryClientProvider>,
  );
  return qc;
}
const later = <T,>() => {
  let done!: (value: T) => void;
  return { answer: new Promise<T>((r) => { done = r; }), done: (value: T) => done(value) };
};

describe("what is sold out", () => {
  const state = (name: string) => screen.findByRole("combobox", { name }) as Promise<HTMLSelectElement>;

  it("is sold out for today, until the shop changes it, or there again", async () => {
    renderPage();
    const select = await state("Ofada rice: Available or sold out");
    expect([...select.options].map((o) => o.text)).toEqual(["Available", "Sold out today", "Sold out until I change it"]);
    expect(select.value).toBe("available");
    api.partner.setAvailability.mockImplementationOnce(async () => change("i1", { is_available: false, sold_out_until: "2099-12-26T04:00:00Z" }));
    fireEvent.change(select, { target: { value: "today" } });
    expect(await screen.findByText("Back by itself: 26 Dec, 5:00 AM")).toBeTruthy();
    expect(api.partner.setAvailability.mock.calls).toEqual([["r-main", "i1", false, "today"]]);
    await waitFor(() => expect(select.disabled).toBe(false));

    api.partner.setAvailability.mockImplementationOnce(async () => change("i1", { is_available: false, sold_out_until: null }));
    fireEvent.change(select, { target: { value: "changed" } });
    await waitFor(() => expect(api.partner.setAvailability).toHaveBeenLastCalledWith("r-main", "i1", false, "changed"));
    await waitFor(() => expect(select.disabled).toBe(false));
    expect(select.value).toBe("changed");
    expect(screen.queryByText(/Back by itself/)).toBeNull();

    api.partner.setAvailability.mockImplementationOnce(async () => change("i1", { is_available: true }));
    fireEvent.change(select, { target: { value: "available" } });
    await waitFor(() => expect(api.partner.setAvailability).toHaveBeenLastCalledWith("r-main", "i1", true, undefined));
    await waitFor(() => expect(select.value).toBe("available"));
  });

  it("speaks of stock to a pharmacy", async () => {
    shop = { id: "r-main", vertical: "pharmacy" };
    renderPage();
    const select = await state("Ofada rice: In stock or out of stock");
    expect([...select.options].map((o) => o.text)).toEqual(["In stock", "Out of stock today", "Out of stock until I change it"]);
  });

  it("saves one thing at a time, but does not keep the others waiting", async () => {
    items = [ITEM, { ...ITEM, id: "i2", name: "Moi moi" }];
    const slow = later<unknown>();
    api.partner.setAvailability.mockImplementationOnce(() => slow.answer);
    renderPage();
    const rice = await state("Ofada rice: Available or sold out");
    fireEvent.change(rice, { target: { value: "today" } });
    fireEvent.change(rice, { target: { value: "changed" } }); // before the page could switch it off
    await waitFor(() => expect(rice.disabled).toBe(true));
    expect(rice.value).toBe("today"); // what was chosen, while it is on its way
    fireEvent.change(await state("Moi moi: Available or sold out"), { target: { value: "today" } });
    await waitFor(() => expect(api.partner.setAvailability).toHaveBeenCalledTimes(2));
    expect(api.partner.setAvailability.mock.calls).toEqual([["r-main", "i1", false, "today"], ["r-main", "i2", false, "today"]]);
    await act(async () => slow.done({}));
    await waitFor(() => expect(rice.disabled).toBe(false));
  });

  it("shows why the server says no, at the thing itself", async () => {
    api.partner.setAvailability.mockRejectedValueOnce(new ApiError(404, "not_found", "Menu item not found"));
    renderPage();
    const select = await state("Ofada rice: Available or sold out");
    fireEvent.change(select, { target: { value: "today" } });
    expect((await screen.findByRole("alert")).textContent).toBe("Menu item not found");
    expect(select.value).toBe("available");
  });
});

describe("the number left", () => {
  const field = (name = "Number left: Ofada rice") => screen.findByRole("spinbutton", { name }) as Promise<HTMLInputElement>;
  const save = () => screen.queryByRole("button", { name: "Save the number left: Ofada rice" });

  it("is empty when the shop does not count, and is saved only when somebody changed it", async () => {
    renderPage();
    const input = await field();
    expect(input.value).toBe("");
    expect(save()).toBeNull();
    fireEvent.submit(input.form!); // Enter, without having typed
    expect(api.partner.setStock).not.toHaveBeenCalled();

    fireEvent.change(input, { target: { value: "12" } });
    api.partner.setStock.mockImplementationOnce(async () => change("i1", { stock_left: 12 }));
    fireEvent.click(save()!);
    fireEvent.submit(input.form!); // a second press, before the page could switch it off
    await waitFor(() => expect(save()).toBeNull());
    expect(api.partner.setStock.mock.calls).toEqual([["r-main", "i1", 12]]);
    expect(input.value).toBe("12");

    fireEvent.change(input, { target: { value: "012" } }); // the same number
    fireEvent.submit(input.form!);
    expect(save()).toBeNull();
    expect(api.partner.setStock).toHaveBeenCalledTimes(1); // saving would put a sold out item back on sale

    fireEvent.change(input, { target: { value: "" } });
    api.partner.setStock.mockImplementationOnce(async () => change("i1", { stock_left: null }));
    fireEvent.click(save()!);
    await waitFor(() => expect(api.partner.setStock).toHaveBeenLastCalledWith("r-main", "i1", null));
    await waitFor(() => expect(save()).toBeNull());
  });

  it("goes down with the orders that come in while nobody types", async () => {
    items = [{ ...ITEM, stock_left: 5 }];
    const qc = renderPage();
    const input = await field();
    expect(input.value).toBe("5");
    change("i1", { stock_left: 4 });
    await act(() => qc.invalidateQueries({ queryKey: ["menu", "r-main"] }));
    await waitFor(() => expect(input.value).toBe("4"));
    api.partner.setStock.mockRejectedValueOnce(new ApiError(403, "forbidden", "You don't have access to this"));
    fireEvent.change(input, { target: { value: "0" } });
    fireEvent.click(save()!);
    expect((await screen.findByRole("alert")).textContent).toBe("You don't have access to this");
    expect(input.value).toBe("0"); // it can be sent again
    expect(api.partner.setStock).toHaveBeenLastCalledWith("r-main", "i1", 0);
  });

  it("goes down by itself on a page that stays open, and does not touch what somebody is typing", async () => {
    vi.useFakeTimers();
    const pass = (seconds: number) => act(async () => { await vi.advanceTimersByTimeAsync(seconds * 1000); });
    try {
      items = [{ ...ITEM, stock_left: 5 }, { ...ITEM, id: "i2", name: "Moi moi", stock_left: 8 }];
      renderPage();
      await pass(0.05);
      const [rice, moi] = screen.getAllByRole<HTMLInputElement>("spinbutton");
      fireEvent.change(moi!, { target: { value: "20" } });
      change("i1", { stock_left: 3 });
      change("i2", { stock_left: 7 });
      await pass(121);
      expect([rice!.value, moi!.value]).toEqual(["3", "20"]);
    } finally {
      vi.useRealTimers();
    }
  });

  it("says that branches share it, when this business has several", async () => {
    shop = { id: "r-main", vertical: "food", business_id: "YC-OFH-1" };
    api.partner.restaurants.mockImplementationOnce(async () => [{ role: "owner", restaurant: shop }, { role: "owner", restaurant: { ...shop, id: "r-lekki" } }]);
    renderPage();
    expect(await screen.findByText(/a number counts for all of them together/)).toBeTruthy();
    cleanup();
    renderPage();
    await field();
    expect(screen.queryByText(/a number counts for all of them together/)).toBeNull();
  });
});

describe("somebody of the kitchen", () => {
  it("says what is sold out and how many are left, but gets no button that the server would refuse", async () => {
    role = "staff";
    groups = [PROTEIN];
    renderPage();
    const buttons = () => screen.queryAllByRole("button").map((b) => b.getAttribute("aria-label") ?? b.textContent!.trim());
    await screen.findByRole("combobox", { name: "Ofada rice: Available or sold out" });
    await waitFor(() => expect(buttons()).toEqual([]));
    expect(screen.getByRole("combobox", { name: "Protein, Fried fish: Available or sold out" })).toBeTruthy();
    fireEvent.change(screen.getByRole("spinbutton", { name: "Number left: Ofada rice" }), { target: { value: "4" } });
    fireEvent.click(screen.getByRole("button", { name: "Save the number left: Ofada rice" }));
    await waitFor(() => expect(api.partner.setStock).toHaveBeenCalledWith("r-main", "i1", 4));
    cleanup();

    role = "manager";
    renderPage();
    await screen.findByRole("button", { name: "Edit Ofada rice" });
    await waitFor(() => expect(buttons()).toEqual(["Import from spreadsheet", "Add item", "Edit Ofada rice", "Add options", "Edit Protein"]));
  });
});

describe("the search", () => {
  it("is there on a long menu, and finds something by any word about it", async () => {
    items = Array.from({ length: 10 }, (_, i) => ({ ...ITEM, id: `i${i}`, name: `Dish ${i}`, description: "" }));
    renderPage();
    await screen.findByText(/^Mains · 10$/);
    expect(screen.queryByRole("searchbox")).toBeNull();
    cleanup();

    items = [...items, { ...ITEM, id: "malt", name: "Malta", brand: "Guinness", unit_label: "33 cl", description: "Cold, non-alcoholic" }];
    renderPage();
    const box = await screen.findByRole("searchbox", { name: "Search your menu" });
    const shown = () => screen.queryAllByRole("button", { name: /^Edit / }).map((b) => b.getAttribute("aria-label"));
    for (const words of ["malt", " guinness  33 ", "cold"]) {
      fireEvent.change(box, { target: { value: words } });
      expect(shown()).toEqual(["Edit Malta"]);
    }
    fireEvent.change(box, { target: { value: "pizza" } });
    expect(shown()).toEqual([]);
    expect(screen.getByText("Nothing on your menu has that name.")).toBeTruthy();
    fireEvent.change(box, { target: { value: "" } });
    expect(shown()).toHaveLength(11);
  });
});

describe("the form of an item", () => {
  const typeIn = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
  const save = () => fireEvent.click(screen.getByRole("button", { name: "Save" }));

  it("says what is wrong beside every field, and starts without a price", async () => {
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Add item" }));
    expect((screen.getByLabelText("Price (₦)") as HTMLInputElement).value).toBe(""); // a 0 would stay in front of what is typed
    expect([...(screen.getByLabelText("Type") as HTMLSelectElement).options].map((o) => o.text))
      .toEqual(["Main dish", "Combo", "Side", "Snack", "Drink", "Dessert", "Extra", "Product"]);
    expect(screen.getByLabelText("Description")).toHaveProperty("maxLength", 400);
    typeIn("Name", "Chapman");
    typeIn("Description", "x".repeat(453)); // pasted by a browser that does not know the limit
    typeIn("Tags", Array.from({ length: 16 }, (_, i) => `tag ${i}`).join(", "));
    save();
    await screen.findByText("Enter a price");
    expect(screen.getAllByRole("alert").map((alert) => alert.textContent))
      .toEqual(["Enter a price", "Keep the description under 400 characters", "Use at most 15 tags"]);
    expect(api.partner.createItem).not.toHaveBeenCalled();
    typeIn("Price (₦)", "3500");
    typeIn("Description", "Cold");
    typeIn("Tags", "cold, , drinks,");
    save();
    await waitFor(() => expect(api.partner.createItem.mock.calls[0]?.[1]).toMatchObject({ name: "Chapman", price_kobo: 350_000, tags: ["cold", "drinks"], kind: "main" }));
  });

  it("says that a category is missing, where a shop has none yet", async () => {
    api.partner.menu.mockResolvedValueOnce({ restaurant: shop, categories: [], items: [], option_groups: [] });
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Add item" }));
    typeIn("Name", "Chapman");
    typeIn("Price (₦)", "3500");
    save();
    expect((await screen.findByRole("alert")).textContent).toBe("Choose a category");
  });

  it("removes something after a second question, once", async () => {
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Edit Ofada rice" }));
    const ask = () => fireEvent.click(screen.getByRole("button", { name: "Remove from your menu" }));
    const question = "Remove Ofada rice from your menu? Orders that have it stay as they are.";
    ask();
    expect(screen.getByText(question)).toBeTruthy();
    const keep = screen.getByRole("button", { name: "Keep it" });
    expect(document.activeElement).toBe(keep);
    fireEvent.click(keep);
    expect(screen.queryByText(question)).toBeNull();

    ask();
    api.partner.deleteItem.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    fireEvent.click(screen.getByRole("button", { name: "Remove it" }));
    expect((await screen.findByRole("alert")).textContent).toBe("We couldn't reach Yummy Chops.");
    expect(screen.getByRole("dialog")).toBeTruthy();

    api.partner.deleteItem.mockClear();
    api.partner.deleteItem.mockImplementationOnce(async () => { items = []; return undefined; });
    fireEvent.click(screen.getByRole("button", { name: "Remove it" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove it" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(await screen.findByText("No items in this category yet.")).toBeTruthy();
    expect(api.partner.deleteItem.mock.calls).toEqual([["r-main", "i1"]]);
  });

  it("says that the other branches lose it too, and offers no removing of something new", async () => {
    shop = { id: "r-main", vertical: "food", business_id: "YC-OFH-1" };
    api.partner.restaurants.mockImplementationOnce(async () => [{ role: "owner", restaurant: shop }, { role: "owner", restaurant: { ...shop, id: "r-lekki" } }]);
    renderPage();
    await screen.findByText(/a number counts for all of them together/);
    fireEvent.click(screen.getByRole("button", { name: "Edit Ofada rice" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove from your menu" }));
    expect(screen.getByText(/Your other branches don't sell it any more either\.$/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    fireEvent.click(screen.getByRole("button", { name: "Add item" }));
    expect(screen.queryByRole("button", { name: "Remove from your menu" })).toBeNull();
  });
});

describe("options", () => {
  beforeEach(() => { groups = [PROTEIN]; });
  const typeIn = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

  it("shows what customers choose, and one choice can be sold out for today", async () => {
    items = [{ ...ITEM, option_group_ids: ["g-protein"] }];
    renderPage();
    const list = within(await screen.findByRole("region", { name: "Options" }));
    expect(list.getByText("Customers choose 1 to 2. Used by Ofada rice.")).toBeTruthy();
    expect(list.getByText("+₦500")).toBeTruthy();
    api.partner.setChoiceAvailability.mockImplementationOnce(async () => {
      groups = [{ ...PROTEIN, choices: [PROTEIN.choices[0]!, { ...PROTEIN.choices[1]!, is_available: false, sold_out_until: "2099-12-26T04:00:00Z" }] }];
      return groups[0]!;
    });
    fireEvent.change(list.getByRole("combobox", { name: "Protein, Fried fish: Available or sold out" }), { target: { value: "today" } });
    expect(await list.findByText("Back by itself: 26 Dec, 5:00 AM")).toBeTruthy();
    expect(api.partner.setChoiceAvailability.mock.calls).toEqual([["r-main", "g-protein", "fish", false, "today"]]);
  });

  it("makes a new group once, however often Save is pressed", async () => {
    groups = [];
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Add options" }));
    typeIn("Name", "Size");
    typeIn("Choice 1", "Regular");
    typeIn("Choice 2", "Large");
    typeIn("Extra price (₦) of choice 2", "800");
    expect(screen.getByText("Customers choose 1.")).toBeTruthy();
    const slow = later<unknown>();
    api.partner.createOptionGroup.mockImplementationOnce(() => slow.answer);
    const save = screen.getByRole("button", { name: "Save" });
    fireEvent.click(save);
    fireEvent.click(save);
    await waitFor(() => expect(save).toHaveProperty("disabled", true));
    expect(api.partner.createOptionGroup).toHaveBeenCalledTimes(1);
    const [, body] = api.partner.createOptionGroup.mock.calls[0]!;
    expect(body).toEqual({
      name: "Size", min_select: 1, max_select: 1, choices: [
        { id: expect.stringMatching(/^c-/), name: "Regular", price_delta_kobo: 0, is_available: true, sold_out_until: null },
        { id: expect.stringMatching(/^c-/), name: "Large", price_delta_kobo: 80_000, is_available: true, sold_out_until: null },
      ],
    });
    expect(body.choices[0]!.id).not.toBe(body.choices[1]!.id);
    expect(api.partner.menu).toHaveBeenCalledTimes(1); // nothing to compare a new one with
    await act(async () => slow.done({}));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("keeps what ran out while the form was open, and the ids of the choices", async () => {
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Edit Protein" }));
    typeIn("Extra price (₦) of choice 2", "700");
    fireEvent.click(screen.getByRole("button", { name: "Add a choice" }));
    typeIn("Choice 3", "Turkey");
    // In the kitchen somebody runs out of chicken now, on another screen.
    const gone = { is_available: false, sold_out_until: "2099-12-26T04:00:00Z" };
    groups = [{ ...PROTEIN, choices: [{ ...PROTEIN.choices[0]!, ...gone }, PROTEIN.choices[1]!] }];
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.partner.updateOptionGroup).toHaveBeenCalled());
    expect(api.partner.updateOptionGroup.mock.calls[0]).toEqual(["r-main", "g-protein", {
      name: "Protein", min_select: 1, max_select: 2, choices: [
        { id: "chicken", name: "Chicken", price_delta_kobo: 0, ...gone },
        { id: "fish", name: "Fried fish", price_delta_kobo: 70_000, is_available: true, sold_out_until: null },
        { id: expect.stringMatching(/^c-/), name: "Turkey", price_delta_kobo: 0, is_available: true, sold_out_until: null },
      ],
    }]);
  });

  it("does not send numbers that no customer could follow, and shows the server's own words", async () => {
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Edit Protein" }));
    typeIn("They must choose", "3");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Not fewer than they must choose")).toBeTruthy();
    typeIn("They can choose up to", "3");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("There are not that many choices")).toBeTruthy();
    typeIn("They must choose", "0");
    typeIn("Choice 1", " ");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Enter a name")).toBeTruthy();
    expect(api.partner.updateOptionGroup).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Remove choice 1" }));
    expect(screen.queryByRole("button", { name: /^Remove choice/ })).toBeNull(); // one has to stay
    api.partner.updateOptionGroup.mockRejectedValueOnce(new ApiError(404, "not_found", "Option group not found"));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Option group not found")).toBeTruthy();
    expect(api.partner.updateOptionGroup.mock.calls[0]![2]).toMatchObject({ min_select: 0, max_select: 3, choices: [{ id: "fish" }] });
  });

  it("belong to an item when they are ticked there; one that the page does not know stays", async () => {
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Edit Ofada rice" }));
    const tick = screen.getByRole("checkbox", { name: "Protein (choose 1 to 2)" });
    expect(tick).toHaveProperty("checked", false);
    fireEvent.click(tick);
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.partner.updateItem).toHaveBeenCalledTimes(1));
    expect(api.partner.updateItem.mock.calls[0]![2]).toMatchObject({ option_group_ids: ["g1", "g-protein"] });

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    fireEvent.click(await screen.findByRole("button", { name: "Edit Ofada rice" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Protein (choose 1 to 2)" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Protein (choose 1 to 2)" }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.partner.updateItem).toHaveBeenCalledTimes(2));
    expect(api.partner.updateItem.mock.calls[1]![2]).toMatchObject({ option_group_ids: ["g1"] });
  });
});

describe("photos", () => {
  it("adds a photo from the item editor at once, shrunk first", async () => {
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Edit Ofada rice" }));
    const file = new File(["x"], "ofada.jpg", { type: "image/jpeg" });
    fireEvent.change(screen.getByLabelText("Change photo"), { target: { files: [file] } });
    await waitFor(() => expect(api.partner.setItemPhoto).toHaveBeenCalledWith("r-main", "i1", "data:image/jpeg;base64,AAAA"));
    expect((await screen.findByAltText("Photo of Ofada rice")).getAttribute("src")).toContain("/v1/media/");
    fireEvent.click(screen.getByRole("button", { name: "Remove photo" }));
    await waitFor(() => expect(api.partner.removeItemPhoto).toHaveBeenCalledWith("r-main", "i1"));
  });

  it("changes one photo at a time, however often it is pressed, and shows why the server says no", async () => {
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Edit Ofada rice" }));
    const choose = (label: string) => fireEvent.change(screen.getByLabelText(label), { target: { files: [new File(["x"], "ofada.jpg", { type: "image/jpeg" })] } });
    const slow = later<MenuItem & { image_url: null }>();
    api.partner.removeItemPhoto.mockImplementationOnce(() => slow.answer);
    const remove = screen.getByRole("button", { name: "Remove photo" });
    fireEvent.click(remove);
    fireEvent.click(remove);
    choose("Change photo");
    await waitFor(() => expect(remove).toHaveProperty("disabled", true));
    await act(async () => slow.done({ ...ITEM, image_url: null }));
    await screen.findByLabelText("Add photo");
    expect(api.partner.removeItemPhoto).toHaveBeenCalledTimes(1);
    expect(api.partner.setItemPhoto).not.toHaveBeenCalled();

    api.partner.setItemPhoto.mockRejectedValueOnce(new ApiError(422, "validation_error", "Choose a photo of at most 5 MB"));
    choose("Add photo");
    expect((await screen.findByRole("alert")).textContent).toBe("Choose a photo of at most 5 MB");
    choose("Add photo");
    expect(await screen.findByAltText("Photo of Ofada rice")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

describe("importing from a spreadsheet", () => {
  it("shows the preview, then imports only when asked", async () => {
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Import from spreadsheet" }));
    const file = new File(["category,name,price\nDrinks,Table water,2300\n"], "prices.csv", { type: "text/csv" });
    fireEvent.change(screen.getByLabelText("Choose CSV file"), { target: { files: [file] } });
    expect(await screen.findByText(/prices\.csv: 1 new, 1 to update, 0 unchanged/)).toBeTruthy();
    expect(api.partner.importMenu).toHaveBeenCalledTimes(1);
    expect(api.partner.importMenu.mock.calls[0]![2]).toBe(false);
    expect(screen.getByText("New categories: Drinks")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Import 2 items" }));
    fireEvent.click(screen.getByRole("button", { name: "Import 2 items" })); // twice would add the new ones twice
    expect(await screen.findByText("Done: 1 added, 1 updated.")).toBeTruthy();
    expect(api.partner.importMenu).toHaveBeenCalledTimes(2);
    expect(api.partner.importMenu.mock.calls[1]![2]).toBe(true);
  });

  it("gives the file that the server gives, with the column for the number left", async () => {
    const server = readFileSync(resolve(import.meta.dirname, "../../../../../../../services/api/src/gudmeal_api/services/menu_tools.py"), "utf-8");
    const { MENU_TEMPLATE } = await import("@/lib/photo");
    const lines = MENU_TEMPLATE.trimEnd().split("\n");
    expect(lines).toHaveLength(4);
    for (const line of lines) expect(server).toContain(`${line}\\n`);
    expect(lines[0]).toMatch(/,number left$/);
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Import from spreadsheet" }));
    expect(screen.getByText(/If you count what you have, fill in number left too/)).toBeTruthy();
  });

  it("will not import while a line has a problem", async () => {
    api.partner.importMenu.mockResolvedValueOnce({
      applied: false, created: 0, updated: 0, unchanged: 0, errors: 1, new_categories: [],
      rows: [{ row: 2, name: "Zobo", category: "Drinks", price_kobo: null, action: "error", error: '"abc" is not a price', changes: [] }],
    });
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Import from spreadsheet" }));
    fireEvent.change(screen.getByLabelText("Choose CSV file"), { target: { files: [new File(["x"], "bad.csv")] } });
    expect(await screen.findByText('"abc" is not a price')).toBeTruthy();
    expect((screen.getByRole("button", { name: "Fix 1 problem first" }) as HTMLButtonElement).disabled).toBe(true);
  });
});

describe("editing a menu item", () => {
  it("stays open with what was typed when the page can't be read again", async () => {
    const qc = renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Edit Ofada rice" }));
    fireEvent.change(screen.getByLabelText("Price (₦)"), { target: { value: "4200" } });
    api.partner.menu.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    await act(() => qc.invalidateQueries({ queryKey: ["menu", "r-main"] }));
    await act(() => new Promise((r) => setTimeout(r, 30))); // the page hears of it a moment later
    expect(qc.getQueryState(["menu", "r-main"])?.status).toBe("error");
    expect((screen.getByLabelText("Price (₦)") as HTMLInputElement).value).toBe("4200");
  });

  it("does not undo a photo that was added or removed while the editor was open", async () => {
    // Photos are saved at once; the form used to send back the photo the item had when the editor opened.
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Edit Ofada rice" }));
    fireEvent.change(screen.getByLabelText("Change photo"), { target: { files: [new File(["x"], "ofada.jpg", { type: "image/jpeg" })] } });
    await waitFor(() => expect(screen.getByAltText("Photo of Ofada rice").getAttribute("src")).toContain("/v1/media/"));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.partner.updateItem).toHaveBeenCalled());
    expect(api.partner.updateItem.mock.calls[0]![2]).not.toHaveProperty("image_url");
  });

  it("says who can eat it, so that a customer who asks for halal or vegetarian food finds it", async () => {
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Edit Ofada rice" }));
    fireEvent.change(screen.getByLabelText("Suitable for"), { target: { value: "Halal, gluten free" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.partner.updateItem).toHaveBeenCalled());
    expect(api.partner.updateItem.mock.calls[0]![2]).toMatchObject({ dietary: ["halal", "gluten_free"] });
  });

  it("keeps the item's photo, prep time and place in the list, which the form does not show", async () => {
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "Edit Ofada rice" }));
    fireEvent.change(screen.getByLabelText("Price (₦)"), { target: { value: "4000" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.partner.updateItem).toHaveBeenCalled());
    const body = api.partner.updateItem.mock.calls[0]![2];
    expect(body).toMatchObject({ price_kobo: 400_000, prep_minutes: 25, position: 3, option_group_ids: ["g1"], spice_level: 2 });
    // Left out, so the server keeps whatever photo the item has by now (tests/integration/test_menu_photos.py), and
    // whether it is sold out and how many are left: an order may have taken the last one meanwhile.
    for (const saved of ["image_url", "is_available", "sold_out_until", "stock_left"]) expect(body).not.toHaveProperty(saved);
  });
});
