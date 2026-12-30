import { ApiError, type PromoCode } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const code = (over: Partial<PromoCode>): PromoCode => ({
  code: "WELCOME500", description: "₦500 off your first order", kind: "fixed", value: 50_000, max_discount_kobo: null, target: "subtotal",
  min_subtotal_kobo: 300_000, funded_by: "platform", restaurant_id: null, starts_at: null, ends_at: null, usage_limit: 100,
  per_customer_limit: 1, used_count: 7, is_active: true, ...over,
});
let permissions = ["promotions:manage"];
const api = {
  me: { get: vi.fn(async () => ({ permissions })) },
  admin: {
    promoCodes: vi.fn(async () => [
      code({}),
      code({ code: "JOLLOF20", kind: "percent", value: 2_000, max_discount_kobo: 200_000, restaurant_id: "r1", funded_by: "restaurant", usage_limit: null, ends_at: "2026-11-30T22:59:59Z" }),
    ]),
    savePromoCode: vi.fn(async (_code: string, _body: object) => ({})),
    promoCodeShops: vi.fn(async () => [{ id: "r1", name: "Ofada Hub", area: "Yaba" }]),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));

const { PromoCodes } = await import("./promo-codes");
const show = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><PromoCodes /></QueryClientProvider>);
const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

describe("promo codes", () => {
  beforeEach(() => {
    HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
    HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
    vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-25T09:00:00Z") });
  });
  afterEach(() => { vi.useRealTimers(); cleanup(); vi.clearAllMocks(); });

  it("says in words what each code gives, how often it was used and which one is over", async () => {
    show();
    const welcome = (await screen.findByText("WELCOME500")).closest("tr")!;
    expect(within(welcome).getByText("₦500 off the order, on orders from ₦3,000")).toBeTruthy();
    expect(within(welcome).getByText("7 of 100")).toBeTruthy();
    const jollof = screen.getByText("JOLLOF20").closest("tr")!;
    expect(jollof.textContent).toContain("20% off the order, at most ₦2,000, on orders from ₦3,000");
    await waitFor(() => expect(jollof.textContent).toContain("Only at Ofada Hub, which pays for it"));
    expect(within(jollof).getByText("Ended 30 Nov")).toBeTruthy();
  });

  it("makes a new code: a percentage with a limit, until the end of its last day in Lagos", async () => {
    show();
    fireEvent.click(await screen.findByRole("button", { name: "New code" }));
    type("Code", "lekki10");
    type("Discount", "percent");
    type("Percent off", "10");
    type("At most (₦, optional)", "1500");
    type("For orders from (₦, optional)", "4000");
    type("Last day (optional)", "2027-01-31");
    expect(screen.getByText("10% off the order, at most ₦1,500, on orders from ₦4,000")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Create code" }));
    await waitFor(() => expect(api.admin.savePromoCode).toHaveBeenCalledWith("LEKKI10", {
      kind: "percent", value: 1_000, max_discount_kobo: 150_000, target: "subtotal", min_subtotal_kobo: 400_000,
      description: "10% off the order, at most ₦1,500, on orders from ₦4,000", funded_by: "platform", restaurant_id: null,
      starts_at: null, ends_at: "2027-01-31T22:59:59.000Z", usage_limit: null, per_customer_limit: 1, is_active: true,
    }));
  });

  it("is changed in a dialog, where nothing that is needed can be left empty, and no 0 means “as many as you like”", async () => {
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Change WELCOME500" }));
    const box = within(screen.getByRole("dialog", { name: "Change WELCOME500" }));
    const save = box.getByRole<HTMLButtonElement>("button", { name: "Save WELCOME500" });
    expect(save.disabled).toBe(false);
    for (const [label, before, wrong, words] of [
      ["Uses per customer", "1", "", "Enter a number"], ["Uses per customer", "1", "0", "At least 1"],
      ["Uses in total (optional)", "100", "0", "At least 1, or nothing"], ["Amount off (₦)", "500", "", "Enter a number"],
    ] as const) {
      type(label, wrong);
      expect([box.getByRole("alert").textContent, save.disabled]).toEqual([words, true]);
      type(label, before);
      expect([box.queryByRole("alert"), save.disabled]).toEqual([null, false]);
    }
    type("Uses in total (optional)", "");
    type("Uses per customer", "2");
    api.admin.savePromoCode.mockRejectedValueOnce(new ApiError(422, "validation_failed", "This code is over already"));
    fireEvent.submit(document.getElementById("promo-code")!);
    expect(await box.findByText("This code is over already")).toBeTruthy();
    fireEvent.submit(document.getElementById("promo-code")!);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    const { code: _c, used_count: _u, ...rest } = code({});
    expect(api.admin.savePromoCode.mock.calls.at(-1)).toEqual(["WELCOME500", { ...rest, description: "₦500 off the order, on orders from ₦3,000", usage_limit: null, per_customer_limit: 2 }]);
  });

  it("does not show for colleagues who may not make codes", async () => {
    permissions = ["analytics:read"];
    show();
    await waitFor(() => expect(api.me.get).toHaveBeenCalled());
    await new Promise((done) => setTimeout(done, 20));
    expect(screen.queryByText("Promo codes")).toBeNull();
    expect(api.admin.promoCodes).not.toHaveBeenCalled();
    permissions = ["promotions:manage"];
  });

  it("says why the codes can't be read, not that there are none, and can ask for them again", async () => {
    api.admin.promoCodes.mockRejectedValueOnce(new ApiError(503, "unavailable", "The codes are not there right now"));
    show();
    expect(await screen.findByText("The codes are not there right now")).toBeTruthy();
    expect(screen.queryByText("No promo codes yet")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    fireEvent.click(await screen.findByRole("button", { name: "Change JOLLOF20" }));
    expect(screen.getByLabelText<HTMLInputElement>("Percent off").value).toBe("20");
  });

  it("never replaces a code by accident, and switching one off changes nothing else", async () => {
    show();
    fireEvent.click(await screen.findByRole("button", { name: "New code" }));
    type("Code", "welcome500");
    type("Amount off (₦)", "900");
    expect(await screen.findByText("This code exists already: press Change beside it in the list.")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Create code" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    fireEvent.click(screen.getByRole("switch", { name: "WELCOME500 on or off" }));
    const { code: _c, used_count: _u, ...rest } = code({});
    await waitFor(() => expect(api.admin.savePromoCode).toHaveBeenCalledWith("WELCOME500", { ...rest, is_active: false }));
  });
});
