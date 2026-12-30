import type { MenuItem, OptionGroup } from "@gudmeal/api-client";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

const { ItemDialog } = await import("./item-dialog");
const { CartProvider } = await import("@/lib/cart");

const choice = (id: string, name: string, price_delta_kobo = 0, is_available = true) => ({ id, name, price_delta_kobo, is_available });
const extra = (slaw = true) => ({ id: "extra", restaurant_id: "r1", name: "Extra side", min_select: 0, max_select: 1, choices: [choice("plantain", "Plantain", 50_000), choice("slaw", "Coleslaw", 30_000, slaw)] });
const size = (reg = true, big = true) => ({ id: "size", restaurant_id: "r1", name: "Size", min_select: 1, max_select: 1, choices: [choice("reg", "Regular", 0, reg), choice("big", "Large", 80_000, big)] });
const groups = { extra: extra(), size: size() } as unknown as Record<string, OptionGroup>;
const item = {
  id: "i1", restaurant_id: "r1", name: "Jollof rice", description: "", price_kobo: 300_000, allergens: [], option_group_ids: ["size", "extra"], is_available: true,
} as unknown as MenuItem;
/** The same dish without anything to choose, so that only the number counts. */
const plain = { ...item, option_group_ids: [] };

const page = (dish: MenuItem, more: { onAdd?: () => void; groups?: object; allergies?: { value: string; onChange: (text: string) => void } } = {}) => (
  <CartProvider>
    <ItemDialog item={dish} restaurantId="r1" restaurantName="Mama Put" onClose={() => undefined} onAdd={more.onAdd} allergies={more.allergies}
      groups={(more.groups ?? groups) as typeof groups} />
  </CartProvider>
);
const add = () => screen.getByRole<HTMLButtonElement>("button", { name: /^Add (to cart )?·/ });
const more = () => screen.getByRole<HTMLButtonElement>("button", { name: "Add one Jollof rice" });
const cartHas = (quantity: number) => window.localStorage.setItem("gudmeal.cart.v2", JSON.stringify({ items: [{
  key: "r1/i1##", restaurant_id: "r1", restaurant_name: "Mama Put", item_id: "i1", name: "Jollof rice", unit_price_kobo: 300_000, quantity, selections: [], selection_labels: [],
}] }));

beforeAll(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
});
afterEach(() => { cleanup(); window.localStorage.clear(); });

describe("in a group order", () => {
  it("asks what the person is allergic to, and the shop gets it in the words it is warned by", () => {
    const onAdd = vi.fn();
    const onChange = vi.fn();
    const allergies = { value: "", onChange };
    const view = render(page(plain, { onAdd, allergies }));
    fireEvent.change(screen.getByLabelText("Any allergies? (optional)"), { target: { value: "peanuts" } });
    expect(onChange).toHaveBeenCalledWith("peanuts"); // the page keeps it for their next dish
    view.rerender(page(plain, { onAdd, allergies: { value: " peanuts ", onChange } }));
    fireEvent.change(screen.getByLabelText(/Notes for the kitchen/), { target: { value: "less pepper" } });
    fireEvent.click(add());
    expect(onAdd).toHaveBeenLastCalledWith({ item_id: "i1", quantity: 1, selections: [], notes: "Allergies: peanuts · less pepper" });

    view.rerender(page(plain, { onAdd, allergies }));
    fireEvent.click(add());
    expect(onAdd).toHaveBeenLastCalledWith(expect.objectContaining({ notes: "less pepper" }));
  });

  it("anywhere else checkout asks it", () => {
    render(page(plain));
    expect(screen.queryByLabelText(/allergies/i)).toBeNull();
  });
});

describe("choosing options", () => {
  it("an optional extra can be taken off again; a required choice can only be changed", () => {
    const onAdd = vi.fn();
    render(page(item, { onAdd }));
    fireEvent.click(screen.getByLabelText(/Regular/));
    fireEvent.click(screen.getByLabelText(/Plantain/));
    expect(add().textContent).toContain("3,500");
    fireEvent.click(screen.getByLabelText(/Coleslaw/)); // one at most: replaces the first
    expect(add().textContent).toContain("3,300");
    fireEvent.click(screen.getByLabelText(/Coleslaw/)); // changed their mind: no extra after all
    expect(add().textContent).toContain("3,000");
    fireEvent.click(screen.getByLabelText(/Regular/));
    fireEvent.click(add());
    expect(onAdd).toHaveBeenCalledWith(expect.objectContaining({ selections: [{ group_id: "size", choice_ids: ["reg"] }] }));
  });

  it("what is sold out is named and can't be chosen", () => {
    render(page(item, { groups: { extra: extra(false), size: size(true, false) } }));
    expect(screen.getByLabelText<HTMLInputElement>(/Coleslaw/).disabled).toBe(true);
    expect(screen.getByLabelText(/Coleslaw/).closest("label")!.textContent).toBe("ColeslawSold out"); // and no price
    expect(screen.getByLabelText<HTMLInputElement>(/Large/).disabled).toBe(true);
    expect(screen.getByLabelText<HTMLInputElement>(/Regular/).disabled).toBe(false);
  });

  it("nothing is left of a choice that has to be made", () => {
    render(page(item, { groups: { extra: extra(), size: size(false, false) } }));
    expect(screen.getByText("Nothing is left for “Size”")).toBeTruthy();
    expect(add().disabled).toBe(true);
  });

  it("what sells out while the dialog is open says so, and can be taken off", () => {
    const view = render(page(item));
    fireEvent.click(screen.getByLabelText(/Regular/));
    fireEvent.click(screen.getByLabelText(/Coleslaw/));
    expect(add().disabled).toBe(false);
    view.rerender(page(item, { groups: { extra: extra(false), size: size() } }));
    expect(screen.getByText("Coleslaw is sold out now. Take it off or choose something else")).toBeTruthy();
    expect(add().disabled).toBe(true);
    fireEvent.click(screen.getByLabelText(/Coleslaw/));
    expect(add().disabled).toBe(false);
    view.rerender(page({ ...item, is_available: false })); // and then the dish itself
    expect(screen.getByText("Sold out")).toBeTruthy();
    expect(add().disabled).toBe(true);
  });
});

describe("a choice that the shop takes off its menu while the dialog is open", () => {
  it("is not chosen any more: it can't be ordered, and nobody could take it off", () => {
    const onAdd = vi.fn();
    const without = { ...extra(), choices: extra().choices.slice(0, 1) };
    const view = render(page(item, { onAdd }));
    fireEvent.click(screen.getByLabelText(/Regular/));
    fireEvent.click(screen.getByLabelText(/Coleslaw/));
    expect(add().textContent).toContain("3,300");
    view.rerender(page(item, { onAdd, groups: { extra: without, size: size() } }));
    expect(add().textContent).toContain("3,000");
    fireEvent.click(add());
    expect(onAdd).toHaveBeenLastCalledWith(expect.objectContaining({ selections: [{ group_id: "size", choice_ids: ["reg"] }] }));
    fireEvent.click(screen.getByLabelText(/Plantain/)); // there is room for another one again
    fireEvent.click(add());
    expect(onAdd.mock.lastCall![0].selections).toContainEqual({ group_id: "extra", choice_ids: ["plantain"] });
  });

  it("has to be made again when one is needed", () => {
    const view = render(page(item));
    fireEvent.click(screen.getByLabelText(/Large/));
    expect(add().disabled).toBe(false);
    view.rerender(page(item, { groups: { extra: extra(), size: { ...size(), choices: size().choices.slice(0, 1) } } }));
    expect(add().disabled).toBe(true);
    fireEvent.click(screen.getByLabelText(/Regular/));
    expect(add().disabled).toBe(false);
  });
});

describe("how many are left", () => {
  it("says it, and no more than that can be added", () => {
    render(page({ ...plain, stock_left: 3 }));
    expect(screen.getByText("Only 3 left")).toBeTruthy();
    fireEvent.click(more());
    expect(more().disabled).toBe(false);
    fireEvent.click(more());
    expect(add().textContent).toContain("9,000");
    expect(more().disabled).toBe(true);
  });

  it("what is in the cart already counts", async () => {
    cartHas(2);
    render(page({ ...plain, stock_left: 3 }));
    await vi.waitFor(() => expect(more().disabled).toBe(true)); // one more, and that is all
    expect(add().disabled).toBe(false);
    cleanup();
    render(page({ ...plain, stock_left: 2 }));
    expect(await screen.findByText("The last 2 are in your cart already")).toBeTruthy();
    expect(add().disabled).toBe(true);
    cleanup();
    cartHas(1);
    render(page({ ...plain, stock_left: 1 }));
    expect(await screen.findByText("The last one is in your cart already")).toBeTruthy();
  });

  it("a group order has a basket of its own: this cart does not count there", async () => {
    cartHas(3);
    const onAdd = vi.fn();
    render(page({ ...plain, stock_left: 3 }, { onAdd }));
    await new Promise((later) => setTimeout(later, 20)); // the saved cart has been read
    fireEvent.click(more());
    fireEvent.click(more());
    expect(more().disabled).toBe(true);
    fireEvent.click(add());
    expect(onAdd).toHaveBeenCalledWith(expect.objectContaining({ item_id: "i1", quantity: 3 }));
  });

  it("there may be less of it by the time it is added", () => {
    const view = render(page({ ...plain, stock_left: 3 }));
    fireEvent.click(more());
    fireEvent.click(more());
    view.rerender(page({ ...plain, stock_left: 1 }));
    expect(screen.getByText("Only 1 left")).toBeTruthy();
    expect(add().textContent).toContain("3,000");
  });

  it("says nothing when the shop does not count, or the server does not say", () => {
    for (const dish of [{ ...plain, stock_left: null }, plain]) {
      render(page(dish));
      expect(screen.queryByText(/left/)).toBeNull();
      for (let i = 1; i < 20; i++) fireEvent.click(more());
      expect(add().textContent).toContain("60,000");
      expect(more().disabled).toBe(true); // enough at once
      cleanup();
    }
  });
});
