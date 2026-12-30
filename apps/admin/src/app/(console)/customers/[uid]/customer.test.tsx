import { ApiError, type CustomerPage as Customer } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a> }));

const T = "2026-12-20T13:20:00Z"; // 2:20 PM in Lagos
/** `GET /v1/admin/customers/{uid}` as in the sample `p3-admin-customer`. */
const ADA: Customer = {
  customer: { uid: "c1", name: "Ada Obi", phone: "+2348011111111", email: "ada@example.com", since: "2025-12-31T23:30:00Z" },
  blocked: null, counts: { orders: 7, completed: 5, called_off_by_customer: 1 },
  orders: [
    { id: "o1", code: "5ZNHD8", vertical: "food", shop: "Jollof Junction", status: "refunded", total_kobo: 612_875, created_at: T },
    { id: "o2", code: "6YXXN3", vertical: "pharmacy", shop: "HealthPlus", status: "completed", total_kobo: 1_772_000, created_at: T },
  ],
  tickets: [
    { id: "t1", reference: "HELP-6XMF9A", category: "missing_item", category_label: "Something is missing", status: "open", order_id: "o1", created_at: T },
    { id: "t2", reference: null, category: "other", category_label: "Something else", status: "resolved", order_id: null, created_at: T },
  ],
  refunds: [{
    id: "r1", order_id: "o1", order_code: "5ZNHD8", payment_id: "p1", amount_kobo: 612_875, reason: "We have no more of it", reason_label: "The shop could not take it", liability: "platform",
    stage: "before_completion", status: "succeeded", requested_by: "restaurant", decided_by: "system", decision_note: null, created_at: T,
  }],
  notices: [{ id: "n1", title: "Refund paid", body: "₦6,128.75 went back to your card.", created_at: T, queued_at: T, sent: { whatsapp: T }, read_at: null }],
};
const BLOCK = { reason: "Asked for the same refund five times", by: "s1", by_name: "Chidi Eze", at: T };
const NOBODY: Customer = {
  customer: { uid: "c3", name: null, phone: null, email: null, since: null }, blocked: { ...BLOCK, by_name: null }, counts: { orders: 0, completed: 0, called_off_by_customer: 0 },
  orders: [], tickets: [], refunds: [], notices: [],
};
const ME = { uid: "me1", permissions: [] as string[] };
let now: Customer;
const customer = vi.fn(async (_uid: string) => now);
const blockCustomer = vi.fn(async (_uid: string, blocked: boolean, reason?: string): Promise<Customer> => (now = { ...now, blocked: blocked ? { ...BLOCK, by: "me1", by_name: "Bisi Ade", reason: reason! } : null }));
const api = { me: { get: async () => ME }, admin: { customer, blockCustomer } };
vi.mock("@/lib/api", () => ({ useApi: () => api }));

const { default: CustomerPage } = await import("./page");
const params = (uid: string) => Object.assign(Promise.resolve({ uid }), { status: "fulfilled", value: { uid } });
async function show(c: Customer = ADA) {
  now = c;
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  qc.setQueryData(["customers-found"], { q: "ada", rows: [] }); // what was found before this page was opened
  render(<QueryClientProvider client={qc}><Suspense><CustomerPage params={params(c.customer.uid)} /></Suspense></QueryClientProvider>);
  await screen.findByRole("heading", { level: 1 });
  await waitFor(() => expect(qc.getQueryData(["me"])).toBeTruthy()); // who is signed in
  await act(async () => { await new Promise((done) => setTimeout(done)); }); // the page knows it too
  return qc;
}
const button = (name: string) => screen.getByRole<HTMLButtonElement>("button", { name });
const why = (value: string) => fireEvent.change(screen.getByLabelText("Why?"), { target: { value } });
const hrefs = () => screen.getAllByRole("link").map((a) => a.getAttribute("href"));

beforeEach(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
  ME.permissions = ["users:read", "orders:read_all", "support:manage", "orders:intervene"];
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("one customer", () => {
  it("shows who it is and how to reach them, what they ordered, asked for and got back, and what they were told", async () => {
    await show();
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Ada Obi");
    expect(screen.getByRole("link", { name: "Call +2348011111111" }).getAttribute("href")).toBe("tel:+2348011111111");
    expect(screen.getByText("With us since 1 Jan 2026")).toBeTruthy(); // in Lagos it was the new year already
    expect(["Orders", "Completed", "Called off by them"].map((label) => screen.getByText(label, { selector: "p" }).nextElementSibling!.textContent)).toEqual(["7", "5", "1"]);
    const rows = within(screen.getByRole("table")).getAllByRole("row").slice(1).map((row) => row.textContent);
    expect(rows).toEqual(["#5ZNHD820 Dec, 2:20 PMJollof Junction₦6,128.75Refunded", "#6YXXN320 Dec, 2:20 PMHealthPlus₦17,720Completed"]);
    const items = screen.getAllByRole("listitem").map((li) => li.textContent);
    expect(items).toEqual([
      "Something is missingHELP-6XMF9A, 20 Dec, 2:20 PMWaiting for our team", "Something elseRequest, 20 Dec, 2:20 PMSolved",
      "₦6,128.75Paid back20 Dec, 2:20 PMThe shop could not take it, order #5ZNHD8", expect.stringMatching(/₦6,128\.75 went back to your card\.Also by WhatsApp 20 Dec, 2:20 PM$/),
    ]);
    expect(hrefs()).toEqual(expect.arrayContaining(["/customers", "mailto:ada@example.com", "/orders/o1", "/orders/o2", "/support/t1", "/support/t2"]));
  });

  it("is blocked with a reason, after a second question, and once", async () => {
    const qc = await show();
    expect(screen.getByText("Can place orders")).toBeTruthy();
    fireEvent.click(button("Block this customer"));
    const dialog = screen.getByRole("dialog", { name: "Block Ada Obi?" });
    expect(dialog.textContent).toContain("They can't place new orders, also not as a new guest with the same phone number.");
    expect(button("Yes, block them").disabled).toBe(true);
    why("  no ");
    expect(button("Yes, block them").disabled).toBe(true);
    why(" Three false claims ");
    const yes = button("Yes, block them");
    fireEvent.click(yes);
    fireEvent.click(yes);
    expect((await screen.findByText("This customer can't order any more.")).getAttribute("role")).toBe("status");
    expect(blockCustomer.mock.calls).toEqual([["c1", true, "Three false claims"]]);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByText("Can't place new orders").parentElement!.textContent).toMatch(/“Three false claims”You, 20 Dec, 2:20 PM/);
    expect(screen.getByText("Blocked")).toBeTruthy();
    expect(qc.getQueryData(["customers-found"])).toBeUndefined(); // that list may be wrong now
  });

  it("is unblocked the same way, also with a reason", async () => {
    await show({ ...ADA, blocked: BLOCK });
    expect(screen.getByText("Can't place new orders").parentElement!.textContent).toMatch(/“Asked for the same refund five times”Chidi Eze, 20 Dec, 2:20 PM/);
    fireEvent.click(button("Unblock this customer"));
    expect(screen.getByRole("dialog", { name: "Unblock Ada Obi?" })).toBeTruthy();
    expect(button("Yes, unblock them").disabled).toBe(true);
    why("It was somebody else");
    fireEvent.click(button("Yes, unblock them"));
    expect(await screen.findByText("The block is lifted.")).toBeTruthy();
    expect(blockCustomer.mock.calls).toEqual([["c1", false, "It was somebody else"]]);
    expect(screen.getByText("Can place orders")).toBeTruthy();
    expect(screen.queryByText("Blocked")).toBeNull();
  });

  it("stays as it is when the server says no, and what was typed too", async () => {
    await show();
    fireEvent.click(button("Block this customer"));
    why("Three false claims");
    blockCustomer.mockRejectedValueOnce(new ApiError(404, "not_found", "Customer not found")); // only for a block that is lifted this is good news
    fireEvent.click(button("Yes, block them"));
    expect(await screen.findByText("Customer not found")).toBeTruthy();
    expect(screen.getByLabelText<HTMLTextAreaElement>("Why?").value).toBe("Three false claims");
    fireEvent.click(button("Cancel"));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByText("Can place orders")).toBeTruthy();
  });

  it.each([
    ["an empty page", () => blockCustomer.mockResolvedValueOnce({ ...NOBODY, blocked: null })],
    ["a 404, from an older server", () => blockCustomer.mockRejectedValueOnce(new ApiError(404, "not_found", "Customer not found"))],
  ])("can be a block without an account; lifting it leaves nothing, and the answer is %s", async (_, answer) => {
    const qc = await show(NOBODY);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Deleted account");
    expect(screen.getByText("Still blocked")).toBeTruthy();
    expect(screen.getByText(/The account is gone\. The block stayed/)).toBeTruthy();
    expect(screen.getByText("No orders yet")).toBeTruthy();
    fireEvent.click(button("Unblock this customer"));
    why("It was somebody else");
    answer();
    fireEvent.click(button("Yes, unblock them"));
    expect(await screen.findByText("The block is lifted. Nothing else is left of this account.")).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByRole("heading", { level: 1 })).toBeNull();
    expect(hrefs()).toEqual(["/customers"]);
    await act(() => qc.invalidateQueries({ queryKey: ["customer"] }));
    expect(customer).toHaveBeenCalledTimes(1); // there is nobody to ask for any more
    expect(qc.getQueryData(["customer", "c3"])).toBeUndefined(); // "back" would show the block again
  });

  it("stays with somebody of whom only orders are left", async () => {
    await show({ ...NOBODY, orders: ADA.orders });
    fireEvent.click(button("Unblock this customer"));
    why("It was somebody else");
    fireEvent.click(button("Yes, unblock them"));
    expect(await screen.findByText("The block is lifted.")).toBeTruthy();
    expect(screen.getByText("Can place orders")).toBeTruthy();
    expect(hrefs()).toContain(`/orders/${ADA.orders[0]!.id}`);
  });

  it("shows customer care why somebody is blocked, and leaves blocking to those who may", async () => {
    ME.permissions = ["users:read"];
    await show({ ...ADA, blocked: BLOCK });
    expect(screen.getByText("“Asked for the same refund five times”")).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
    expect(hrefs()).toEqual(["/customers", "tel:+2348011111111", "mailto:ada@example.com"]); // no pages their role can't open
    cleanup();
    await show();
    expect(screen.queryByText("Can place orders")).toBeNull();
  });

  it("can be asked for again when it could not be read", async () => {
    now = ADA;
    customer.mockRejectedValueOnce(new ApiError(503, "unavailable", "The server is busy"));
    render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><Suspense><CustomerPage params={params("c1")} /></Suspense></QueryClientProvider>);
    expect(await screen.findByText("The server is busy")).toBeTruthy();
    fireEvent.click(button("Try again"));
    await waitFor(() => expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Ada Obi"));
  });

  it("says that a customer does not exist, and leads back to the search", async () => {
    customer.mockRejectedValueOnce(new ApiError(404, "not_found", "Customer not found"));
    render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><Suspense><CustomerPage params={params("c9")} /></Suspense></QueryClientProvider>);
    expect((await screen.findByRole("alert")).textContent).toContain("This customer does not exist");
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
    expect(hrefs()).toEqual(["/customers"]);
  });
});
