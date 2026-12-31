import { ApiError, type Receipt } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

/** The receipt printer shown after a payment (ADR-0019). */
const getReceipt = vi.fn();
const printReceipt = vi.fn();
const replace = vi.fn();
vi.mock("@/lib/api", () => ({ useApi: () => ({ orders: { receipt: getReceipt, printReceipt } }) }));
const router = { replace };
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("next/link", () => ({
  default: ({ href, children, className }: { href: string; children: React.ReactNode; className?: string }) => <a href={href} className={className}>{children}</a>,
}));

const { ReceiptScreen } = await import("./receipt-screen");
const { ReceiptPrinter } = await import("./ui/receipt-printer");

const receipt = (over: Partial<Receipt> = {}): Receipt => ({
  id: "o1", number: "YC-7K2M9P", order_id: "o1", order_code: "7K2M9P", customer_id: "u1", customer_name: "Ada Obi", service: "food",
  service_name: "Food", seller: "Jollof Junction", seller_address: "12 Admiralty Way, Lekki Phase 1", summary: [],
  lines: [
    { name: "Party Jollof Rice", quantity: 2, amount_kobo: 1_100_000, details: ["Protein: Chicken"] },
    { name: "Chapman", quantity: 2, amount_kobo: 300_000, details: [] },
  ],
  charges: [
    { label: "Subtotal", amount_kobo: 1_400_000 },
    { label: "Delivery fee", amount_kobo: 90_000 },
    { label: "Service fee", amount_kobo: 70_000 },
    { label: "VAT", amount_kobo: 12_000 },
    { label: "Discount", amount_kobo: -50_000 },
  ],
  total_kobo: 1_522_000, savings_kobo: 0, refunded_kobo: 0, paid_with: "Card, bank transfer or USSD", payment_reference: "YC-ABC123",
  paid_at: "2026-11-17T08:30:00Z", ordered_at: "2026-11-17T08:29:00Z", issued_at: "2026-11-17T08:30:05Z", printed_at: null,
  print_count: 0, saved: false, ...over,
});

function show(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

beforeAll(() => {
  // jsdom has no modal dialogs
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  getReceipt.mockReset();
  printReceipt.mockReset();
  replace.mockReset();
});

describe("receipt printer", () => {
  it("is a Yummy Chops printer that says what to do, in plain sight", () => {
    render(<ReceiptPrinter receipt={receipt()} />);
    expect(screen.getByText("Yummy Chops")).toBeTruthy(); // the maker's mark; nothing is printed yet
    expect(screen.queryByText("Total paid")).toBeNull();
    const hint = screen.getByText("Press the red PRINT button to print your receipt");
    expect(hint.className).toContain("font-bold");
    expect(screen.getByRole("button", { name: "Print receipt" }).textContent).toBe("PRINT");
  });

  it("prints what was paid for when PRINT is pressed, and the paper can be torn off", async () => {
    const onPrint = vi.fn();
    render(<ReceiptPrinter receipt={receipt()} onPrint={onPrint} />);
    fireEvent.click(screen.getByRole("button", { name: "Print receipt" }));
    await waitFor(() => expect(onPrint).toHaveBeenCalledTimes(1));

    const paper = screen.getByRole("button", { name: /Pull it, or press Enter, to tear it off/ });
    for (const text of [
      "Jollof Junction", "12 Admiralty Way, Lekki Phase 1", "Receipt YC-7K2M9P", "Order #7K2M9P", "Ada Obi", "2 x Party Jollof Rice",
      "₦11,000", "Protein: Chicken", "2 x Chapman", "Subtotal", "₦14,000", "Delivery fee", "Service fee", "VAT", "-₦500",
      "Total paid", "₦15,220", "Card, bank transfer or USSD", "Ref YC-ABC123", "THANK YOU",
    ]) {
      expect(within(paper).getByText(text), text).toBeTruthy();
    }
    expect(screen.getByText("Printing your receipt… press PRINT to stop")).toBeTruthy();

    // PRINT again stops the feed; once more prints a second copy onto the same strip.
    fireEvent.click(screen.getByRole("button", { name: "Print receipt" }));
    await waitFor(() => expect(screen.getByText("Pull the receipt to tear it off, or press PRINT for another copy")).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: "Print receipt" }));
    await waitFor(() => expect(onPrint).toHaveBeenCalledTimes(2));
    expect(within(paper).getAllByText("Total paid")).toHaveLength(2);

    fireEvent.keyDown(paper, { key: "Enter" });
    expect(screen.queryByRole("button", { name: /Pull it, or press Enter/ })).toBeNull();
    expect(screen.getByText("Press the red PRINT button to print your receipt")).toBeTruthy();
  });

  it("prints a package receipt, refunds and Plus savings", async () => {
    render(<ReceiptPrinter receipt={receipt({
      seller: "Yummy Chops", seller_address: "Package Delivery", service_name: "Package Delivery", lines: [],
      summary: ["From Lekki Phase 1 to Victoria Island", "Small package: documents"], charges: [{ label: "Delivery fee", amount_kobo: 150_000 }],
      total_kobo: 150_000, paid_with: "Card, bank transfer or USSD", payment_reference: null, refunded_kobo: 150_000, savings_kobo: 20_000,
    })} />);
    fireEvent.click(screen.getByRole("button", { name: "Print receipt" }));
    const paper = await screen.findByRole("button", { name: /Pull it/ });
    expect(within(paper).getByText("From Lekki Phase 1 to Victoria Island")).toBeTruthy();
    expect(within(paper).getByText("Card, bank transfer or USSD")).toBeTruthy();
    expect(within(paper).getByText("Refunded")).toBeTruthy();
    expect(within(paper).getByText("Saved with Yummy Chops Plus")).toBeTruthy();
    expect(within(paper).queryByText(/^Ref /)).toBeNull();
  });
});

describe("receipt screen after paying", () => {
  it("keeps the receipt under My receipts when PRINT is pressed", async () => {
    getReceipt.mockResolvedValue(receipt());
    printReceipt.mockResolvedValue(receipt({ saved: true, print_count: 1, printed_at: "2026-11-17T08:31:00Z" }));
    show(<ReceiptScreen orderId="o1" />);
    const print = await screen.findByRole("button", { name: "Print receipt" });
    expect(getReceipt).toHaveBeenCalledWith("o1");
    expect(screen.queryByRole("status")).toBeNull(); // not kept until it is printed
    expect(screen.getByRole("link", { name: "Track my order" }).getAttribute("href")).toBe("/orders/o1");
    expect(screen.getByRole("link", { name: "My receipts" }).getAttribute("href")).toBe("/receipts");

    fireEvent.click(print);
    await waitFor(() => expect(printReceipt).toHaveBeenCalledWith("o1"));
    expect((await screen.findByRole("status")).textContent).toBe("Saved to My receipts");

    // A long receipt can be read in full.
    fireEvent.click(screen.getByRole("button", { name: "Read receipt" }));
    const dialog = document.querySelector("dialog")!;
    expect(dialog.hasAttribute("open")).toBe(true);
    expect(within(dialog).getByText("Total paid")).toBeTruthy();
  });

  it("says so when the receipt could not be saved, so the customer can press PRINT again", async () => {
    getReceipt.mockResolvedValue(receipt());
    printReceipt.mockRejectedValue(new Error("offline"));
    show(<ReceiptScreen orderId="o1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Print receipt" }));
    expect(await screen.findByText("Could not save the receipt. Check your connection, then press PRINT again")).toBeTruthy();
    expect(screen.queryByRole("status")).toBeNull();
  });

  const notPaid = new ApiError(409, "order_not_paid", "This order has not been paid for yet, so there is no receipt");
  const wait = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

  it("waits a moment for whoever has just paid, because the order hears of the payment a little later", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    getReceipt.mockRejectedValueOnce(notPaid).mockRejectedValueOnce(notPaid).mockResolvedValue(receipt());
    show(<ReceiptScreen orderId="o1" />);
    await wait(1_000);
    expect(screen.getByRole("status").textContent).toBe("Getting your receipt…");
    expect(screen.queryByRole("heading")).toBeNull(); // nobody who paid reads that they did not
    await wait(3_000);
    expect(screen.getByRole("button", { name: "Print receipt" })).toBeTruthy();
    expect(getReceipt).toHaveBeenCalledTimes(3);
    expect(replace).not.toHaveBeenCalled();
  });

  it("opens the order itself when it is still not paid after that", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    getReceipt.mockRejectedValue(notPaid);
    show(<ReceiptScreen orderId="o1" />);
    await wait(10_000);
    expect(replace).not.toHaveBeenCalled();
    await wait(5_000);
    expect(replace.mock.calls).toEqual([["/orders/o1"]]);
    expect(screen.queryByRole("button", { name: "Print receipt" })).toBeNull();
    const asked = getReceipt.mock.calls.length;
    await wait(30_000);
    expect(getReceipt).toHaveBeenCalledTimes(asked);
  });

  it("can be asked for again when it could not be read, and goes back to the order", async () => {
    getReceipt.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops. Check your connection and try again."));
    show(<ReceiptScreen orderId="o1" />);
    expect(await screen.findByRole("heading", { name: "Receipt unavailable" })).toBeTruthy();
    expect(screen.getByText("We couldn't reach Yummy Chops. Check your connection and try again.")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Back to the order" }).getAttribute("href")).toBe("/orders/o1");
    expect(replace).not.toHaveBeenCalled();
    getReceipt.mockResolvedValue(receipt());
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("button", { name: "Print receipt" })).toBeTruthy();
  });

  it("everything on the printer can be pressed with a thumb, and the paper fits on a narrow phone", async () => {
    getReceipt.mockResolvedValue(receipt());
    show(<ReceiptScreen orderId="o1" />);
    const read = await screen.findByRole("button", { name: "Read receipt" });
    for (const el of [read, screen.getByRole("link", { name: "Track my order" }), screen.getByRole("link", { name: "My receipts" })]) {
      expect(el.className).toMatch(/\bmin-h-11\b/);
    }
    expect(screen.getByRole("button", { name: "Turn sound off" }).className).toMatch(/\bsize-11\b/);
    fireEvent.click(read);
    const paper = screen.getByText("Total paid").closest<HTMLElement>("[style*='--u:']")!; // where the size of the paper is set
    expect(paper.className).toMatch(/\bmax-w-full\b/); // it is 336 px wide, a dialog on a phone is less
  });
});
