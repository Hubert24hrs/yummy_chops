import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { goToPaymentPage, HowToPay, ordersPaidTogether } from "./payment-page";

const assign = vi.fn();
const payment = { provider: "paystack", reference: "YC-1", authorization_url: "https://checkout.test/YC-1", amount_kobo: 450_000 };

beforeEach(() => vi.stubGlobal("location", Object.assign(new URL("http://localhost:3000/checkout"), { assign })));
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
  window.sessionStorage.clear();
});

describe("the payment page", () => {
  it("says how customers pay, with nothing to choose", () => {
    render(<HowToPay />);
    expect(screen.getByText("Card, bank transfer or USSD on a secure payment page")).toBeTruthy();
    expect(screen.queryByRole("radio")).toBeNull();
  });

  it("opens the secure page of the payment that was started", () => {
    goToPaymentPage(payment);
    expect(assign.mock.calls).toEqual([["https://checkout.test/YC-1"]]);
    expect(ordersPaidTogether("YC-1")).toEqual([]); // one order: nothing to remember
  });

  it("remembers which orders one payment covers, until the next payment", () => {
    goToPaymentPage({ ...payment, order_ids: ["o1", "o2"] });
    expect(assign).toHaveBeenCalledWith("https://checkout.test/YC-1");
    expect(ordersPaidTogether("YC-1")).toEqual(["o1", "o2"]);
    expect(ordersPaidTogether("YC-OTHER")).toEqual([]);
    expect(ordersPaidTogether(null)).toEqual([]);
    goToPaymentPage({ ...payment, reference: "YC-2", order_ids: ["o5"] });
    expect(ordersPaidTogether("YC-1")).toEqual([]);
  });

  it("still opens the page when the browser keeps nothing", () => {
    vi.stubGlobal("sessionStorage", { setItem: () => { throw new Error("blocked"); }, removeItem: () => undefined, getItem: () => { throw new Error("blocked"); }, clear: () => undefined });
    goToPaymentPage({ ...payment, order_ids: ["o1", "o2"] });
    expect(assign).toHaveBeenCalledWith("https://checkout.test/YC-1");
    expect(ordersPaidTogether("YC-1")).toEqual([]);
  });
});
