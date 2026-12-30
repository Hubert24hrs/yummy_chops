import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const auth = {
  user: null as null | { uid: string }, loading: false, isGuest: false, guestError: null as unknown, sessionEnded: false, continueAsGuest: vi.fn(),
};
const verify = vi.fn();
const replace = vi.fn();
const push = vi.fn();
vi.mock("@/lib/auth", () => ({ useAuth: () => auth }));
vi.mock("@/lib/api", () => ({ useApi: () => ({ payments: { verify } }) }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams("order_id=o1&reference=YC-ABC123"),
  useRouter: () => ({ replace, push }),
}));
vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a>,
}));

const { default: CallbackPage } = await import("./page");

function show(qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  return render(<QueryClientProvider client={qc}><CallbackPage /></QueryClientProvider>);
}

afterEach(() => {
  cleanup();
  verify.mockReset();
  replace.mockReset();
  push.mockReset();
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
    verify.mockResolvedValue({ status: "abandoned", order_id: "o1", purpose: "order", failure_reason: "abandoned" });
    show();
    expect(await screen.findByText(/The payment was not finished\. If you did send the money, your order updates by itself/)).toBeTruthy();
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
