import { ApiError } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const auth = {
  user: null as null | { uid: string }, loading: false, isGuest: false, guestError: null as unknown, sessionEnded: false, continueAsGuest: vi.fn(),
};
const verify = vi.fn();
const checkout = vi.fn();
const group = vi.fn();
const replace = vi.fn();
const push = vi.fn();
const api = { payments: { verify }, orders: { checkout }, groups: { get: group } };
const PARAMS = "order_id=o1&reference=YC-ABC123";
let params = PARAMS;
vi.mock("@/lib/auth", () => ({ useAuth: () => auth }));
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(params),
  useRouter: () => ({ replace, push }),
}));
vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a>,
}));

const { default: CallbackPage } = await import("./page");
const { CartProvider } = await import("@/lib/cart");
const { keepTyped, typedBefore } = await import("@/lib/address");

function show(qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  return render(<QueryClientProvider client={qc}><CartProvider><CallbackPage /></CartProvider></QueryClientProvider>);
}

afterEach(() => {
  cleanup();
  for (const fn of [verify, checkout, group, replace, push]) fn.mockReset();
  params = PARAMS;
  vi.unstubAllGlobals();
  window.localStorage.clear();
  window.sessionStorage.clear();
});

describe("payment return page", () => {
  it("waits for the guest sign-in instead of asking anyone to sign in", () => {
    auth.user = null;
    auth.guestError = null;
    show();
    expect(screen.queryByRole("link", { name: /Sign in/ })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Return to the Yummy Chops app" })).toBeNull();
    expect(verify).not.toHaveBeenCalled();
  });

  it("sends app payments back to the app when this browser cannot sign in a guest", () => {
    auth.user = null;
    auth.guestError = new Error("offline");
    show();
    expect(screen.getByRole("heading", { name: "Return to the Yummy Chops app" })).toBeTruthy();
    expect(screen.queryByRole("link", { name: /Sign in/ })).toBeNull();
    expect(verify).not.toHaveBeenCalled();
    auth.guestError = null;
  });

  it("somebody whose sign-in ended while they were paying signs in again and comes back to this payment", () => {
    auth.user = null;
    auth.sessionEnded = true;
    window.history.replaceState(null, "", "/checkout/callback?order_id=o1&reference=YC-ABC123");
    show();
    expect(screen.getByRole("heading", { name: "Sign in again to see your orders" })).toBeTruthy();
    expect(verify).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(push).toHaveBeenCalledWith(`/login?next=${encodeURIComponent("/checkout/callback?order_id=o1&reference=YC-ABC123")}`);
    auth.sessionEnded = false;
  });

  it("a guest whose check fails (an app payment opened here) is told the app checks it", async () => {
    auth.user = { uid: "guest-1" };
    auth.isGuest = true;
    verify.mockRejectedValue(new Error("not yours"));
    show();
    expect(await screen.findByText(/Paid in the Yummy Chops app\?/)).toBeTruthy();
    auth.isGuest = false;
  });

  it("verifies the payment for a signed-in website customer", async () => {
    auth.user = { uid: "cust-1" };
    verify.mockResolvedValue({ status: "succeeded", order_id: "o1", purpose: "order" });
    show();
    await waitFor(() => expect(screen.getByRole("heading", { name: "Payment confirmed" })).toBeTruthy());
    expect(verify).toHaveBeenCalledWith("YC-ABC123");
    // The order is paid for: the receipt printer comes next (ADR-0019).
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/orders/o1/receipt"));
    expect(screen.getByRole("link", { name: "Print my receipt" }).getAttribute("href")).toBe("/orders/o1/receipt");
  });

  it("after one card payment for several shops' orders, verifies the one reference and opens Orders", async () => {
    auth.user = { uid: "cust-1" };
    window.sessionStorage.setItem("gudmeal.checkout.orders.v1", JSON.stringify({ reference: "YC-ABC123", orderIds: ["o1", "o2"] }));
    verify.mockResolvedValue({ status: "succeeded", order_id: "o1", purpose: "order" });
    show();
    await waitFor(() => expect(screen.getByText(/Your 2 orders have been sent/)).toBeTruthy());
    expect(verify).toHaveBeenCalledTimes(1);
    expect(verify).toHaveBeenCalledWith("YC-ABC123");
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/orders"));
    expect(replace).not.toHaveBeenCalledWith("/orders/o1/receipt");
    window.sessionStorage.clear();
  });

  it("a basket payment (the API's answer for several shops) opens Orders even without the remembered order list", async () => {
    auth.user = { uid: "cust-1" };
    window.sessionStorage.clear();
    verify.mockResolvedValue({ status: "succeeded", order_id: null, purpose: "basket" });
    show();
    await waitFor(() => expect(screen.getByText(/orders have been sent to their shops/)).toBeTruthy());
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/orders"));
    expect(replace).not.toHaveBeenCalledWith(expect.stringContaining("undefined"));
    expect(document.querySelector('a[href*="undefined"]')).toBeNull();
  });

  it("a basket payment with the remembered order list says how many orders were sent", async () => {
    auth.user = { uid: "cust-1" };
    window.sessionStorage.setItem("gudmeal.checkout.orders.v1", JSON.stringify({ reference: "YC-ABC123", orderIds: ["o1", "o2", "o3"] }));
    verify.mockResolvedValue({ status: "succeeded", order_id: null, purpose: "basket" });
    show();
    await waitFor(() => expect(screen.getByText(/Your 3 orders have been sent/)).toBeTruthy());
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/orders"));
    window.sessionStorage.clear();
  });

  it("does not open the receipt printer for a membership payment or while a payment is unconfirmed", async () => {
    auth.user = { uid: "cust-1" };
    verify.mockResolvedValue({ status: "succeeded", order_id: null, purpose: "plus" });
    show();
    await waitFor(() => expect(screen.getByRole("heading", { name: "You're a Yummy Chops Plus member" })).toBeTruthy());
    expect(replace).not.toHaveBeenCalled();
    cleanup();

    verify.mockResolvedValue({ status: "failed", order_id: "o1", purpose: "order", failure_reason: "Declined" });
    show();
    await waitFor(() => expect(screen.getByRole("heading", { name: "Payment not completed" })).toBeTruthy());
    expect(replace).not.toHaveBeenCalled();
  });

  it("a paid membership is read again by its page, also when that page was open a moment ago", async () => {
    auth.user = { uid: "cust-1" };
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    qc.setQueryData(["plus"], { member: false });
    verify.mockResolvedValue({ status: "succeeded", order_id: null, purpose: "plus" });
    show(qc);
    expect((await screen.findByRole("link", { name: "See my membership" })).getAttribute("href")).toBe("/plus");
    await waitFor(() => expect(qc.getQueryState(["plus"])!.isInvalidated).toBe(true));
  });

  it("says “not charged” only when the API said the payment failed", async () => {
    auth.user = { uid: "cust-1" };
    verify.mockResolvedValue({ status: "failed", order_id: "o1", purpose: "order", failure_reason: null });
    show();
    expect(await screen.findByText("The payment was not successful. You have not been charged.")).toBeTruthy();
    expect(screen.getByRole("link", { name: "View order" }).getAttribute("href")).toBe("/orders/o1");
    cleanup();

    // Left unfinished (a bank transfer can still arrive): no promise that nothing was taken.
    verify.mockResolvedValue({ status: "abandoned", order_id: "o1", purpose: "order", failure_reason: "No payment was confirmed within a day" });
    show();
    expect(await screen.findByText(/^You left the payment page before paying\. If you did send the money, your order updates by itself/)).toBeTruthy();
    expect(screen.queryByText(/The bank says/)).toBeNull(); // that is our own note
    expect(screen.queryByText(/not been charged/)).toBeNull();
    cleanup();

    // The money came in but does not match the order: the team checks it, and the customer must not pay again.
    verify.mockResolvedValue({ status: "flagged", order_id: "o1", purpose: "order", failure_reason: "amount_mismatch" });
    show();
    expect(await screen.findByRole("heading", { name: "We are checking your payment" })).toBeTruthy();
    expect(screen.getByText(/Please do not pay again/)).toBeTruthy();
    expect(screen.queryByText(/not been charged|amount_mismatch/)).toBeNull();
    // Our team needs the number of the payment to find it: the form has it already.
    expect(screen.getByRole("link", { name: "Contact support" }).getAttribute("href")).toBe("/support/new?payment=YC-ABC123");
  });

  it("a payment that failed never shows the provider's bare word, but does show its sentence", async () => {
    auth.user = { uid: "cust-1" };
    for (const [failure_reason, words] of [["failed", null], ["insufficient_funds", null], ["Insufficient funds on the card", "The bank says: Insufficient funds on the card"]] as const) {
      verify.mockResolvedValue({ status: "failed", order_id: "o1", purpose: "order", failure_reason });
      show();
      expect(await screen.findByText("The payment was not successful. You have not been charged.")).toBeTruthy();
      expect(screen.queryByText(/The bank says/)?.textContent ?? null).toBe(words);
      expect(document.body.textContent).not.toMatch(/insufficient_funds|^failed$/);
      cleanup();
    }
  });

  it("“Try again” opens the payment page again for the same order, and says why when that can't be", async () => {
    auth.user = { uid: "cust-1" };
    const assign = vi.fn();
    vi.stubGlobal("location", Object.assign(new URL("http://localhost:3000/checkout/callback"), { assign }));
    verify.mockResolvedValue({ status: "abandoned", order_id: "o1", purpose: "order", failure_reason: "abandoned" });
    checkout.mockRejectedValueOnce(new ApiError(409, "invalid_transition", "This order is already cancelled"));
    checkout.mockResolvedValueOnce({ order_id: "o1", reference: "ref-2", authorization_url: "https://checkout.test/o1" });
    show();
    const again = await screen.findByRole("button", { name: "Try again" });
    fireEvent.click(again);
    expect(await screen.findByText("This order is already cancelled")).toBeTruthy();
    expect(screen.queryByText("Something went wrong")).toBeNull();
    expect(screen.getByRole("link", { name: "View order" }).getAttribute("href")).toBe("/orders/o1");
    fireEvent.click(again);
    await waitFor(() => expect(assign).toHaveBeenCalledWith("https://checkout.test/o1"));
    expect(checkout.mock.calls.map(([id]) => id)).toEqual(["o1", "o1"]);
    expect(verify).toHaveBeenCalledTimes(1);
  });

  it("what can't be paid again here leads to where it can: a group's share, several shops' orders, a membership", async () => {
    auth.user = { uid: "cust-1" };
    const again = async (url: string, purpose: string) => {
      params = url;
      verify.mockResolvedValue({ status: "failed", order_id: null, purpose, failure_reason: null });
      show();
      const href = (await screen.findByRole("link", { name: "Try again" })).getAttribute("href");
      expect(screen.queryByRole("link", { name: "View order" })).toBeNull();
      cleanup();
      return href;
    };
    expect(await again("order_id=o1&group_order_id=g1&reference=YC-ABC123", "group_share")).toBe("/group/g1");
    expect(await again("order_id=o1&reference=YC-ABC123", "basket")).toBe("/orders");
    expect(await again("purpose=plus&reference=YC-ABC123", "plus")).toBe("/plus");
  });

  it("after a share is paid: whether the store has the order now, as the group itself says", async () => {
    auth.user = { uid: "cust-1" };
    params = "group_order_id=g1&reference=YC-ABC123";
    verify.mockResolvedValue({ status: "succeeded", order_id: null, purpose: "group_share" });
    const news = async (g: object | Error, words: string | null) => {
      if (g instanceof Error) group.mockRejectedValue(g);
      else group.mockResolvedValue(g);
      show();
      expect(await screen.findByRole("heading", { name: "Your share is paid" })).toBeTruthy();
      await waitFor(() => expect(group).toHaveBeenCalledWith("g1"));
      await waitFor(() => expect(screen.queryByText(/The order/)?.textContent ?? null).toBe(words));
      expect(screen.getByRole("link", { name: "Back to the group order" }).getAttribute("href")).toBe("/group/g1");
      cleanup();
    };
    await news({ remaining_kobo: 250_000, order: { status: "pending_payment" } }, "The order goes to the store as soon as everyone has paid.");
    await news({ remaining_kobo: 0, order: { status: "submitted_to_restaurant" } }, "Everyone has paid. The order has gone to the store.");
    await news({ remaining_kobo: 0, order: { status: "cancelled" } }, null);
    await news(new Error("offline"), null);
  });

  it("forgets the address that was typed at checkout once everything is ordered and paid, and not before", async () => {
    auth.user = { uid: "cust-1" };
    keepTyped("cust-1", { line1: "12 Ogui Road" } as never);
    verify.mockResolvedValue({ status: "failed", order_id: "o1", purpose: "order", failure_reason: null });
    show();
    await screen.findByRole("button", { name: "Try again" });
    expect(typedBefore("cust-1").line1).toBe("12 Ogui Road");
    cleanup();
    verify.mockResolvedValue({ status: "succeeded", order_id: "o1", purpose: "order" });
    // Another order was paid: what is in the cart still goes to that address.
    const line = { key: "r1/a##", restaurant_id: "r1", restaurant_name: "Shop", item_id: "a", name: "Rice", unit_price_kobo: 1, quantity: 1, selections: [], selection_labels: [] };
    window.localStorage.setItem("gudmeal.cart.v2", JSON.stringify({ items: [line] }));
    show();
    await screen.findByRole("heading", { name: "Payment confirmed" });
    expect(typedBefore("cust-1").line1).toBe("12 Ogui Road");
    cleanup();
    window.localStorage.clear();
    show();
    await screen.findByRole("heading", { name: "Payment confirmed" });
    expect(typedBefore("cust-1")).toEqual({});
  });

  it("asks again every 2 s while the payment is still pending, then opens the orders", async () => {
    auth.user = { uid: "cust-1" };
    window.sessionStorage.setItem("gudmeal.checkout.orders.v1", JSON.stringify({ reference: "YC-ABC123", orderIds: ["o1", "o2"] }));
    verify
      .mockResolvedValueOnce({ status: "pending", order_id: "o1", purpose: "order" })
      .mockResolvedValueOnce({ status: "pending", order_id: "o1", purpose: "order" })
      .mockResolvedValue({ status: "succeeded", order_id: "o1", purpose: "order" });
    show();
    expect(await screen.findByRole("heading", { name: "Confirming your payment…" })).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Payment not completed" })).toBeNull();
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/orders"), { timeout: 6000 });
    expect(verify).toHaveBeenCalledTimes(3);
    window.sessionStorage.clear();
  });

  it("when the check itself fails, says so, offers to try again and never says “not charged”", async () => {
    auth.user = { uid: "cust-1" };
    verify.mockRejectedValueOnce(new Error("We couldn't reach Yummy Chops. Check your connection and try again."));
    show();
    expect(await screen.findByRole("heading", { name: "We could not check your payment" })).toBeTruthy();
    expect(screen.getByText(/If you were charged, your order updates by itself: you do not need to pay again/)).toBeTruthy();
    expect(screen.queryByText(/not been charged/)).toBeNull();
    expect(screen.queryByRole("heading", { name: "Payment not completed" })).toBeNull();
    expect(replace).not.toHaveBeenCalled();

    verify.mockResolvedValue({ status: "succeeded", order_id: "o1", purpose: "order" });
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { name: "Payment confirmed" })).toBeTruthy();
    expect(verify).toHaveBeenCalledTimes(2);
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/orders/o1/receipt"));
  });
});
