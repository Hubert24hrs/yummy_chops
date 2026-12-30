import { ApiError, formatWhen, type Refund, type RefundProposal, type SupportTicket } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a> }));

const at = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();
const FULL: SupportTicket = {
  id: "t1", reference: "HELP-6XMF9A", order_id: "o1", order_code: "6YXXN3", restaurant_name: "Jollof Junction", restaurant_id: "r1", rider_id: "d1", rider_name: "Musa Bello",
  category: "missing_item", category_label: "Something is missing", description: "The drink was not in the bag.", lines: [{ line: 1, name: "Chapman", quantity: 2 }, { line: null, name: "Moi Moi", quantity: 1 }],
  photos: 2, payment_reference: null, status: "open", status_label: "Waiting for our team", resolution: "We ask the shop.", created_at: at(60), updated_at: at(10),
  opened_by: "c1", opened_by_role: "customer", opened_by_name: "Ada Obi", missing_item_ids: [], priority: "high", channel: "app",
  messages: [{ at: at(50), from: "team", text: "We ask the shop.", by_name: "Chidi Eze" }, { at: at(10), from: "customer", text: "Any news?", by_name: null }],
  notes: [{ at: at(30), by: "Chidi Eze", text: "The shop agrees" }], shop_response: { at: at(40), by_name: null, text: "Sorry, it was left on the counter." },
  assigned_to: "s1", assigned_name: "Chidi Eze", waiting_since: at(10), answer_due_at: at(-110), solve_due_at: at(5), overdue: true, first_answer_at: at(50), resolved_at: null, refund: null,
  rating: null, rating_comment: null, escalated_at: null, escalation_reason: null, reopened: 0, reopened_at: null, emergency: false,
};
/** What an older server sends. */
const OLD = {
  id: "t0", order_id: null, category: "other", description: "Where are you?", status: "resolved", resolution: "In Lagos and Enugu.", created_at: at(90), updated_at: at(80),
  opened_by: "c9", missing_item_ids: [], priority: "normal", channel: "web",
} as SupportTicket;
const PROPOSAL: RefundProposal = {
  reason_code: "other", in_full: false, reasons: [{ code: "missing_item", label: "Something was missing", about_items: true }, { code: "other", label: "Something else", about_items: false }],
  paid: { food: 1_600_000, delivery: 80_000, service: 80_000, vat: 12_000 }, left: { food: 1_600_000, delivery: 80_000, service: 80_000, vat: 12_000 }, left_kobo: 1_772_000,
  plan: { reason_code: "missing_item", amount_kobo: 500_000, parts: { food: 500_000 }, lines: [], liability: "restaurant", auto: false, shop_kobo: 0, rider_kobo: 0 },
  lines: [{ line: 0, name: "Party Jollof Rice", quantity: 2, left: 2, paid_kobo: 1_100_000 }, { line: 1, name: "Chapman", quantity: 2, left: 2, paid_kobo: 500_000 }],
};
const ME = { uid: "me1", permissions: [] as string[] };
let now: SupportTicket;
type Sent = Record<string, unknown>;
const resolveTicket = vi.fn(async (_id: string, change: Sent): Promise<SupportTicket> => (now = { ...now, ...(change.assigned_to === "me" ? { assigned_to: "me1", assigned_name: "Bisi Ade" } : {}) }));
const ticket = vi.fn(async (_id: string) => now);
const photo = vi.fn(async (_id: string, n: number) => new Blob([String(n)]));
const supportPeople = vi.fn(async () => [{ uid: "me1", name: "Bisi Ade" }, { uid: "s1", name: "Chidi Eze" }, { uid: "s2", name: "Tolu Ojo" }]);
const refundProposal = vi.fn(async (..._asked: unknown[]) => PROPOSAL);
const api = { me: { get: async () => ME }, support: { photo }, admin: { ticket, resolveTicket, supportPeople, refundProposal, updateAlert: vi.fn() } };
vi.mock("@/lib/api", () => ({ useApi: () => api }));

const { default: TicketPage } = await import("./page");
const params = (id: string) => Object.assign(Promise.resolve({ id }), { status: "fulfilled", value: { id } });
async function show(t: SupportTicket = FULL) {
  now = t;
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><Suspense><TicketPage params={params(t.id)} /></Suspense></QueryClientProvider>);
  await screen.findByRole("heading", { level: 1 });
  await waitFor(() => expect(qc.getQueryData(["me"])).toBeTruthy()); // who is signed in
  await act(async () => { await new Promise((done) => setTimeout(done)); }); // the page knows it too
}
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const fill = (label: string | RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const sent = () => resolveTicket.mock.calls.map(([, change]) => JSON.parse(JSON.stringify(change)) as Sent);
const hrefs = () => screen.getAllByRole("link").map((a) => a.getAttribute("href"));

beforeEach(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
  URL.createObjectURL = vi.fn(() => "blob:photo");
  URL.revokeObjectURL = vi.fn();
  ME.permissions = ["support:manage", "orders:read_all", "users:read", "refunds:request", "restaurants:manage", "riders:manage"];
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("one request", () => {
  it("reads as a conversation, in the order of time; what only our team sees says so", async () => {
    await show();
    const said = within(screen.getByRole("list", { name: "What was said" })).getAllByRole("listitem").map((li) => li.textContent);
    expect(said).toEqual([
      expect.stringMatching(/^Ada Obi \(customer\).*The drink was not in the bag\.$/),
      expect.stringMatching(/^Chidi Eze.*We ask the shop\.$/),
      expect.stringMatching(/^Jollof Junction.*The shop's reply\. Only our team sees it\.Sorry, it was left on the counter\.$/),
      expect.stringMatching(/^Chidi Eze.*A note\. Only our team sees it\.The shop agrees$/),
      expect.stringMatching(/^Ada Obi \(customer\).*Any news\?$/),
    ]);
    expect(screen.getByRole("heading", { level: 1 }).parentElement!.textContent).toBe(`Something is missingHELP-6XMF9AHighWaiting for our team Overdue since ${formatWhen(FULL.solve_due_at)}`);
    expect(screen.getByText("2 × Chapman")).toBeTruthy();
    expect(screen.getByText("1 × Moi Moi")).toBeTruthy();
    expect(screen.getByText("First answer").parentElement!.textContent).toBe(`First answer${formatWhen(FULL.first_answer_at)}`);
  });

  it("shows the photos, fetched with the sign-in, and each opens in full size", async () => {
    await show();
    const second = await screen.findByRole("img", { name: "Photo 2 of 2" });
    expect(screen.getByRole("img", { name: "Photo 1 of 2" })).toBeTruthy();
    expect([second.getAttribute("src"), second.closest("a")!.getAttribute("href"), second.closest("a")!.target]).toEqual(["blob:photo", "blob:photo", "_blank"]);
    expect(photo.mock.calls).toEqual([["t1", 0], ["t1", 1]]);
    expect(URL.createObjectURL).toHaveBeenCalledTimes(2);
    cleanup();
    expect(URL.revokeObjectURL).toHaveBeenCalledTimes(2); // the addresses are given up again
  });

  it("asks again for a photo that did not come", async () => {
    photo.mockRejectedValueOnce(new ApiError(503, "unavailable", "The photo could not be read"));
    await show({ ...FULL, photos: 1 });
    const problem = await screen.findByRole("alert");
    expect(problem.textContent).toContain("The photo could not be read");
    fireEvent.click(within(problem).getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("img", { name: "Photo 1 of 1" })).toBeTruthy();
  });

  it("leads to the order, the customer, the shop and the rider, for those who may open them", async () => {
    await show();
    expect(hrefs()).toEqual(expect.arrayContaining(["/support", "/orders/o1", "/customers/c1", "/restaurants/r1", "/riders/d1"]));
    cleanup();
    ME.permissions = ["support:manage"];
    await show({ ...FULL, photos: 0 });
    expect(hrefs()).toEqual(["/support"]);
    expect(screen.queryByRole("button", { name: "Refund the customer" })).toBeNull(); // needs refunds:request
  });

  it("does not break on a request from an older server", async () => {
    await show(OLD);
    const said = within(screen.getByRole("list", { name: "What was said" })).getAllByRole("listitem").map((li) => li.textContent);
    expect(said).toEqual([expect.stringMatching(/^A customer.*Where are you\?$/), expect.stringMatching(/^Our team.*In Lagos and Enugu\.$/)]);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("other");
    expect(photo).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "Refund the customer" })).toBeNull(); // no order
  });

  it("says why it can't be shown", async () => {
    const open = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><Suspense><TicketPage params={params("nope")} /></Suspense></QueryClientProvider>);
    ticket.mockRejectedValueOnce(new ApiError(404, "not_found", "Ticket not found"));
    open();
    expect((await screen.findByRole("alert")).textContent).toContain("This request does not exist");
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
    expect(hrefs()).toEqual(["/support"]);
    cleanup();
    ticket.mockRejectedValueOnce(new ApiError(503, "unavailable", "The server is busy"));
    open();
    expect((await screen.findByRole("alert")).textContent).toContain("The server is busy");
    now = FULL;
    press("Try again");
    expect(await screen.findByRole("heading", { level: 1 })).toBeTruthy();
  });

  it("shows an alert as the alert that it is", async () => {
    await act(async () => {
      now = { ...FULL, id: "watch-1", category: "operations", title: "No rider for 20 minutes", description: "Nobody takes it.", rule: "no_rider", status: "resolved", resolution: "Solved by Chidi Eze", photos: 0 };
      render(<QueryClientProvider client={new QueryClient()}><Suspense><TicketPage params={params("watch-1")} /></Suspense></QueryClientProvider>);
    });
    expect((await screen.findByRole("article", { name: "No rider for 20 minutes" })).textContent).toContain("Solved");
    expect(screen.queryByLabelText("Your answer")).toBeNull();
  });
});

describe("what our team does with it", () => {
  it("answers, once however often it is pressed, and asks again before the field is empty", async () => {
    await show();
    let answer = (_t: SupportTicket) => {};
    resolveTicket.mockImplementationOnce(() => new Promise((resolve) => { answer = resolve; }));
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "Answer" }).disabled).toBe(true);
    fill("Your answer", "  Your money is on its way.  ");
    expect(screen.getByText(/Ada Obi \(customer\) reads this and gets a notice\. Chidi Eze has this request\./)).toBeTruthy();
    press("Answer");
    press("Answer");
    press("Answer and solve");
    await waitFor(() => expect(screen.getByRole<HTMLButtonElement>("button", { name: "Answer" }).disabled).toBe(true));
    press("Answer");
    expect(sent()).toEqual([{ resolution: "Your money is on its way." }]);
    now = { ...FULL, status: "in_progress", status_label: "Our team is on it", messages: [...FULL.messages!, { at: at(0), from: "team", text: "Your money is on its way.", by_name: "Bisi Ade" }] };
    await act(async () => answer(now));
    expect((await screen.findByText("Your answer was sent.")).getAttribute("role")).toBe("status");
    expect(screen.getByText("Your money is on its way.")).toBeTruthy();
    expect(screen.getByLabelText<HTMLTextAreaElement>("Your answer").value).toBe("");
  });

  it("no longer says that the answer was sent when something else was done", async () => {
    const said = () => screen.queryByText("Your answer was sent.");
    await show();
    for (const next of [() => press("Take it"), () => { fill("A note for our team", "Called her"); press("Save the note"); }]) {
      fill("Your answer", "We are looking.");
      press("Answer");
      await waitFor(() => expect(said()).toBeTruthy());
      next();
      await waitFor(() => expect(said()).toBeNull());
    }
  });

  it("says why a senior should look at it only while it is with one", async () => {
    const why = () => screen.queryByText(/The code does not reach her new number/)?.textContent;
    await show({ ...FULL, status: "escalated", escalated_at: at(5), escalation_reason: "The code does not reach her new number" });
    expect(why()).toBe("Why a senior should look at it: The code does not reach her new number");
    cleanup();
    await show({ ...FULL, status: "in_progress", escalated_at: at(5), escalation_reason: "The code does not reach her new number" });
    expect(why()).toBeUndefined();
  });

  it("answers and solves in one step; a solved one can be opened again", async () => {
    await show();
    fill("Your answer", "Your money is back.");
    resolveTicket.mockImplementationOnce(async () => (now = { ...FULL, status: "resolved", status_label: "Solved", overdue: false }));
    press("Answer and solve");
    const again = await screen.findByRole("button", { name: "Open it again" });
    expect(sent()).toEqual([{ status: "resolved", resolution: "Your money is back." }]);
    expect(["Take it", "Pass on to…", "Ask a senior", "Answer and solve"].map((name) => screen.queryByRole("button", { name }))).toEqual([null, null, null, null]);
    fireEvent.click(again);
    await waitFor(() => expect(sent().at(-1)).toEqual({ status: "in_progress" }));
  });

  it("keeps the words when the server says no, and says why", async () => {
    await show();
    fill("Your answer", "Sorry!");
    resolveTicket.mockRejectedValueOnce(new ApiError(409, "conflict", "Somebody else has just changed this request"));
    press("Answer");
    expect((await screen.findByRole("alert")).textContent).toContain("Somebody else has just changed this request");
    expect(screen.getByLabelText<HTMLTextAreaElement>("Your answer").value).toBe("Sorry!");
    expect(screen.queryByText("Your answer was sent.")).toBeNull();
    await waitFor(() => expect(ticket).toHaveBeenCalledTimes(2)); // how it is now
  });

  it("writes a note that is not an answer", async () => {
    await show();
    fill("A note for our team", "Called the shop twice");
    press("Save the note");
    await waitFor(() => expect(sent()).toEqual([{ note: "Called the shop twice" }]));
    await waitFor(() => expect(screen.getByLabelText<HTMLTextAreaElement>("A note for our team").value).toBe(""));
  });

  it("takes it, which changes nothing else and tells nobody", async () => {
    await show();
    expect(screen.getByRole("heading", { name: "Chidi Eze has it" })).toBeTruthy();
    press("Take it");
    expect(await screen.findByRole("heading", { name: "You have this request" })).toBeTruthy();
    expect(sent()).toEqual([{ assigned_to: "me" }]);
    expect(screen.queryByRole("button", { name: "Take it" })).toBeNull();
  });

  it("passes it on to a colleague, with a note, or back to nobody", async () => {
    await show();
    press("Pass on to…");
    const dialog = screen.getByRole("dialog", { name: "Pass it on" });
    const who = await within(dialog).findByLabelText<HTMLSelectElement>("Who should have it?");
    expect([...who.options].map((o) => o.textContent)).toEqual(["Choose somebody…", "Tolu Ojo", "Nobody: whoever is free takes it"]);
    fireEvent.change(who, { target: { value: "s2" } });
    fireEvent.change(within(dialog).getByLabelText("What should they know? (optional)"), { target: { value: "She calls at 3 PM" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Pass it on" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(sent()).toEqual([{ assigned_to: "s2", note: "She calls at 3 PM" }]);
    press("Pass on to…");
    fireEvent.change(await screen.findByLabelText("Who should have it?"), { target: { value: "nobody" } });
    press("Pass it on");
    await waitFor(() => expect(sent().at(-1)).toEqual({ assigned_to: null }));
  });

  it("says in the dialog why it could not be passed on, and on the page when that is closed", async () => {
    await show();
    resolveTicket.mockRejectedValueOnce(new ApiError(422, "validation_failed", "This person can't work on tickets"));
    press("Pass on to…");
    fireEvent.change(await screen.findByLabelText("Who should have it?"), { target: { value: "s2" } });
    press("Pass it on");
    expect(within(await screen.findByRole("dialog")).getByRole("alert").textContent).toContain("This person can't work on tickets");
    press("Cancel");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("alert").textContent).toContain("This person can't work on tickets");
  });

  it("asks a senior only with a reason, and says that they are told", async () => {
    await show();
    press("Ask a senior");
    const dialog = screen.getByRole("dialog", { name: "Ask a senior to look at it" });
    expect(within(dialog).getByText("Ada Obi (customer) is told that a senior member of our team has the request now.")).toBeTruthy();
    const ask = within(dialog).getByRole<HTMLButtonElement>("button", { name: "Ask a senior" });
    expect(ask.disabled).toBe(true);
    fill("Why?", "She wants more than the rules give");
    fireEvent.click(ask);
    await waitFor(() => expect(sent()).toEqual([{ status: "escalated", note: "She wants more than the rules give" }]));
  });

  it("changes how urgent it is only when that is saved", async () => {
    await show();
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
    fill("How urgent is it?", "urgent");
    expect(resolveTicket).not.toHaveBeenCalled();
    press("Save");
    await waitFor(() => expect(sent()).toEqual([{ priority: "urgent" }]));
  });
});

describe("money back for the customer", () => {
  it("starts with what the request is about, and sends the answer together with the refund", async () => {
    await show();
    press("Refund the customer");
    const dialog = screen.getByRole("dialog", { name: "Refund the customer" });
    // The Chapmans are on the order; what is not on it any more can't be refunded with it.
    expect((await within(dialog).findByRole<HTMLInputElement>("checkbox", { name: /Chapman/ })).checked).toBe(true);
    expect(within(dialog).getByRole<HTMLSelectElement>("combobox", { name: "What happened?" }).value).toBe("missing_item");
    fireEvent.change(await within(dialog).findByLabelText("Answer to the customer"), { target: { value: "Sorry! We asked for your money back." } });
    const send = within(dialog).getByRole<HTMLButtonElement>("button", { name: "Answer, and ask for the refund" });
    await waitFor(() => expect(send.disabled).toBe(false));
    resolveTicket.mockImplementationOnce(async () => (now = { ...FULL, refund: { id: "f1", amount_kobo: 500_000, status: "requested", decision_note: null } }));
    fireEvent.click(send);
    fireEvent.click(send);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(sent()).toEqual([{
      resolution: "Sorry! We asked for your money back.", reason_code: "missing_item", lines: [{ line: 1, quantity: 2 }], refund_amount_kobo: 500_000, refund_liability: "restaurant",
    }]);
    expect(screen.getByText(/Refund of/).textContent).toBe("Refund of ₦5,000 Waits for a decision");
  });

  const back = (over: Partial<Refund> = {}): Refund => ({
    id: "f1", order_id: "o1", payment_id: "p1", amount_kobo: 250_000, reason: "The drink was missing", reason_code: "missing_item", reason_label: "Something was missing", liability: "restaurant",
    stage: "after_completion", status: "succeeded", requested_by: "s1", requested_by_name: "Chidi Eze", decided_by: "f9", decided_by_name: "Ngozi Eze", decision_note: null, created_at: at(40),
    decided_at: at(35), completed_at: at(34), things: [{ name: "Chapman", quantity: 1 }], ...over,
  });

  it("shows every refund of the order, also from its page, and starts with what has not gone back yet", async () => {
    await show({
      ...FULL, refund: { id: "f2", amount_kobo: 100_000, status: "requested", decision_note: null }, still_missing: [{ line: 1, quantity: 1 }],
      order_refunds: [back(), back({ id: "f2", amount_kobo: 100_000, status: "requested", requested_by: "me1", decided_by: null, reason_label: "It came late", things: [] })],
    });
    const list = screen.getByRole("heading", { name: "Refunds of this order" }).parentElement!;
    expect(within(list).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      `₦2,500Paid back${formatWhen(at(34))}Something was missing: 1 × ChapmanAsked for by Chidi Eze, ${formatWhen(at(40))}Decided by Ngozi Eze, ${formatWhen(at(35))}`,
      `₦1,000Waits for a decisionIt came lateAsked for by you, ${formatWhen(at(40))}`,
    ]);
    expect(screen.queryByText(/^Refund of/)).toBeNull(); // its own refund is in the list
    press("Refund the customer");
    const dialog = within(screen.getByRole("dialog", { name: "Refund the customer" }));
    expect((await dialog.findByRole<HTMLInputElement>("checkbox", { name: /Chapman/ })).checked).toBe(true);
    expect(dialog.getByLabelText<HTMLSelectElement>("How many of Chapman").value).toBe("1"); // two were missing, one went back
    expect(dialog.queryByText("What this request is about was refunded already.")).toBeNull();
  });

  it("ticks nothing when all of it went back already, and says so", async () => {
    await show({ ...FULL, still_missing: [], order_refunds: [back({ things: [{ name: "Chapman", quantity: 2 }] })] });
    press("Refund the customer");
    const dialog = within(screen.getByRole("dialog", { name: "Refund the customer" }));
    expect(await dialog.findByText("What this request is about was refunded already.")).toBeTruthy();
    expect(dialog.getAllByRole<HTMLInputElement>("checkbox").map((box) => box.checked)).toEqual([false, false]);
    fireEvent.change(dialog.getByLabelText("Answer to the customer"), { target: { value: "Sorry!" } });
    expect(dialog.getByRole<HTMLButtonElement>("button", { name: "Answer, and ask for the refund" }).disabled).toBe(true);
    cleanup();
    await show({ ...FULL, lines: [], still_missing: [], order_refunds: [] }); // it was never about single things
    press("Refund the customer");
    await screen.findByLabelText("Answer to the customer");
    expect(screen.queryByText("What this request is about was refunded already.")).toBeNull();
    expect(screen.queryByRole("heading", { name: "Refunds of this order" })).toBeNull();
  });

  it("tells customer care at once that they can't stop an order that still runs, and to pass it on", async () => {
    refundProposal.mockResolvedValueOnce({ ...PROPOSAL, in_full: true });
    await show();
    press("Refund the customer");
    const dialog = within(screen.getByRole("dialog", { name: "Refund the customer" }));
    expect(await dialog.findByText(/^This order is not over yet\. .*pass it on to them\.$/)).toBeTruthy();
    expect([dialog.queryByLabelText("Answer to the customer"), dialog.queryByRole("button", { name: "Answer, and ask for the refund" })]).toEqual([null, null]);
    fireEvent.click(dialog.getAllByRole("button", { name: "Close" }).at(-1)!);
    press("Pass on to…");
    expect(await screen.findByRole("dialog", { name: "Pass it on" })).toBeTruthy();
  });

  it("shows the server's no, and reads again how it is", async () => {
    await show();
    press("Refund the customer");
    fireEvent.change(await screen.findByLabelText("Answer to the customer"), { target: { value: "Sorry!" } });
    const send = screen.getByRole<HTMLButtonElement>("button", { name: "Answer, and ask for the refund" });
    await waitFor(() => expect(send.disabled).toBe(false));
    resolveTicket.mockRejectedValueOnce(new ApiError(403, "permission_denied", "You do not have permission to perform this action"));
    fireEvent.click(send);
    expect(within(await screen.findByRole("dialog")).getByRole("alert").textContent).toContain("You do not have permission to perform this action");
    await waitFor(() => expect(ticket).toHaveBeenCalledTimes(2));
  });

  it("is not offered on a rider's own request: the words would go to the rider", async () => {
    await show({ ...FULL, opened_by: "d1", opened_by_role: "rider", opened_by_name: "Musa Bello", category: "payment" });
    expect(screen.queryByRole("button", { name: "Refund the customer" })).toBeNull();
    expect(hrefs()).toContain("/orders/o1");
    expect(hrefs()).not.toContain("/customers/d1");
  });
});
