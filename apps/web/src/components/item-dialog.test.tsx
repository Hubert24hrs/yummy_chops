import type { MenuItem, OptionGroup } from "@gudmeal/api-client";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

const { ItemDialog } = await import("./item-dialog");
const { CartProvider } = await import("@/lib/cart");

const choice = (id: string, name: string, price_delta_kobo = 0) => ({ id, name, price_delta_kobo, is_available: true });
const groups = {
  extra: { id: "extra", restaurant_id: "r1", name: "Extra side", min_select: 0, max_select: 1, choices: [choice("plantain", "Plantain", 50_000), choice("slaw", "Coleslaw", 30_000)] },
  size: { id: "size", restaurant_id: "r1", name: "Size", min_select: 1, max_select: 1, choices: [choice("reg", "Regular"), choice("big", "Large", 80_000)] },
} as unknown as Record<string, OptionGroup>;
const item = {
  id: "i1", restaurant_id: "r1", name: "Jollof rice", description: "", price_kobo: 300_000, allergens: [], option_group_ids: ["size", "extra"],
} as unknown as MenuItem;

beforeAll(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
});
afterEach(cleanup);

describe("choosing options", () => {
  it("an optional extra can be taken off again; a required choice can only be changed", () => {
    const onAdd = vi.fn();
    render(<CartProvider><ItemDialog item={item} groups={groups} restaurantId="r1" restaurantName="Mama Put" onClose={() => undefined} onAdd={onAdd} /></CartProvider>);
    fireEvent.click(screen.getByLabelText(/Regular/));
    fireEvent.click(screen.getByLabelText(/Plantain/));
    expect(screen.getByRole("button", { name: /Add/ }).textContent).toContain("3,500");
    fireEvent.click(screen.getByLabelText(/Coleslaw/)); // one at most: replaces the first
    expect(screen.getByRole("button", { name: /Add/ }).textContent).toContain("3,300");
    fireEvent.click(screen.getByLabelText(/Coleslaw/)); // changed their mind: no extra after all
    expect(screen.getByRole("button", { name: /Add/ }).textContent).toContain("3,000");
    fireEvent.click(screen.getByLabelText(/Regular/));
    fireEvent.click(screen.getByRole("button", { name: /Add/ }));
    expect(onAdd).toHaveBeenCalledWith(expect.objectContaining({ selections: [{ group_id: "size", choice_ids: ["reg"] }] }));
  });
});
