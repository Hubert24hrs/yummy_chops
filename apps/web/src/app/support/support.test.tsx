import { ApiError, type MyTicket, type PersonalNotice, type SupportContacts } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ComponentProps } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 });

let support: SupportContacts;
let requests: MyTicket[] = [];
let notices: PersonalNotice[] = [];
const auth = { user: null as { uid: string } | null, loading: false, guestError: null as unknown, retryGuest: vi.fn(), sessionEnded: false };
const api = {
  support: { mine: vi.fn(async (_role?: string) => requests) },
  me: { notifications: vi.fn(async (_app: string) => notices) },
};
const publicConfig = vi.fn(async (): Promise<object> => ({ support }));
vi.mock("@/lib/auth", () => ({ useAuth: () => auth }));
vi.mock("@/lib/api", () => ({
  publicApi: { catalog: { publicConfig: () => publicConfig() } },
  useApi: () => api,
}));
vi.mock("next/link", () => ({ default: (props: ComponentProps<"a">) => <a {...props} /> }));

const { default: SupportPage } = await import("./page");

function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}><SupportPage /></QueryClientProvider>);
}

beforeEach(() => {
  support = { whatsapp: "", phone: "", email: "customercare@yummy247.com", hours: "", placeholders: true };
  Object.assign(auth, { user: { uid: "u1" }, guestError: null, sessionEnded: false });
  requests = [];
  notices = [];
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

/** As the server answered on 25 December 2026. */
const request: MyTicket = {
  id: "t1", reference: "HELP-6XMF9A", order_id: "o1", order_code: "6YXXN3", restaurant_name: "Jollof Junction", category: "missing_item",
  category_label: "Something is missing", description: "The drink was not in the bag.", lines: [{ line: 0, name: "Party Jollof Rice", quantity: 1 }], photos: 1,
  payment_reference: null, status: "in_progress", status_label: "Our team is on it", resolution: "Sorry! We asked for your money back.",
  messages: [{ at: "2025-12-25T17:45:54Z", from: "team", text: "Sorry! We asked for your money back." }], resolved_at: null, rating: null, rating_comment: null,
  created_at: "2025-12-25T17:45:53Z", updated_at: "2025-12-25T17:45:54Z", refund: null, answer_text: null,
  can: { reply: true, photo: true, escalate: true, reopen: false, rate: false },
};
const list = async () => (await screen.findByRole("heading", { name: "Your requests" })).parentElement!;

describe("a customer's requests", () => {
  it("are listed with their number, what they are about, how far they are and the last thing that was written", async () => {
    requests = [
      request,
      { ...request, id: "t2", reference: "HELP-222222", category_label: "Payment or refund", order_id: null, order_code: null, messages: [], description: "Paid twice", status_label: "Waiting for our team" },
    ];
    show();
    const [first, second] = await within(await list()).findAllByRole("link");
    expect(first!.getAttribute("href")).toBe("/support/t1");
    expect(first!.textContent).toBe("Something is missingOur team is on itOur team: Sorry! We asked for your money back.HELP-6XMF9A · Order #6YXXN3 · 25 Dec, 6:45 PM");
    expect(second!.textContent).toBe("Payment or refundWaiting for our teamPaid twiceHELP-222222 · 25 Dec, 6:45 PM");
    expect(api.support.mine).toHaveBeenCalledWith("customer"); // not what they wrote as a rider or for a shop
  });

  it("a new answer stands out, in bold and in words", async () => {
    requests = [request, { ...request, id: "t2" }, { ...request, id: "t3" }];
    const notice = { id: "n1", kind: "support", title: "Our answer", body: "Sorry!", data: { ticket_id: "t1", role: "customer" }, created_at: "2025-12-25T17:45:54Z", read_at: null };
    notices = [notice, { ...notice, id: "n2", data: { ticket_id: "t2" }, read_at: "2025-12-25T18:00:00Z" }, { ...notice, id: "n3", kind: "order", data: { ticket_id: "t3" } }];
    show();
    const badge = await screen.findByText("New answer"); // only one
    expect(badge.closest("a")!.getAttribute("href")).toBe("/support/t1");
    expect(badge.closest("a")!.className).toContain("font-bold");
    expect(within(await list()).getAllByRole("link")[1]!.className).not.toContain("font-bold");
  });

  it("a request that was only received has no new answer yet", async () => {
    const sent: MyTicket = { ...request, status: "open", status_label: "Waiting for our team", resolution: null, messages: [] };
    const written = [{ at: "2025-12-25T17:50:00Z", from: "team" as const, text: "Which drink was it?" }];
    const late = { status: "escalated" as const, status_label: "A senior colleague will look at it" }; // nobody answered in time
    requests = [
      sent, { ...sent, id: "t2", ...late }, // no word from our team
      { ...sent, id: "t3", messages: written }, { ...sent, id: "t4", ...late, messages: written },
      { ...sent, id: "t5", status: "in_progress", status_label: "Our team is on it" },
    ];
    notices = requests.map((t) => ({ id: `n-${t.id}`, kind: "support", title: "We have your request", body: t.reference!, data: { ticket_id: t.id, role: "customer" }, created_at: t.created_at, read_at: null }));
    show();
    const badges = await screen.findAllByText("New answer");
    expect(badges.map((b) => b.closest("a")!.getAttribute("href"))).toEqual(["/support/t3", "/support/t4", "/support/t5"]);
  });

  it("shows the newest five, and all of them on request", async () => {
    requests = Array.from({ length: 7 }, (_, i) => ({ ...request, id: `t${i}` }));
    show();
    expect(await within(await list()).findAllByRole("link")).toHaveLength(5);
    fireEvent.click(screen.getByRole("button", { name: "Show all 7" }));
    expect(within(await list()).getAllByRole("link")).toHaveLength(7);
  });

  it("an answer that waits is never hidden behind the newest five", async () => {
    requests = Array.from({ length: 8 }, (_, i) => ({ ...request, id: `t${i}` }));
    notices = [{ id: "n1", kind: "support", title: "Our answer", body: "Sorry!", data: { ticket_id: "t6" }, created_at: "2025-12-25T17:45:54Z", read_at: null }];
    show();
    expect((await screen.findByText("New answer")).closest("a")!.getAttribute("href")).toBe("/support/t6");
    const links = async () => within(await list()).getAllByRole("link").map((a) => a.getAttribute("href"));
    expect(await links()).toEqual(["t0", "t1", "t2", "t3", "t4", "t6"].map((id) => `/support/${id}`));
    fireEvent.click(screen.getByRole("button", { name: "Show all 8" }));
    expect(await links()).toHaveLength(8);
    expect(screen.queryByRole("button", { name: /^Show all/ })).toBeNull();
  });

  it("an answer from before the conversations were kept has only the last thing that we said", async () => {
    requests = [{ id: "t0", order_id: null, category: "missing_item", description: "The plantain was missing", status: "resolved", resolution: "We refunded ₦800.", created_at: "2025-12-24T10:00:00Z", updated_at: "2025-12-24T11:00:00Z" }];
    show();
    const old = await within(await list()).findByRole("link");
    expect(old.textContent).toBe("Your requestOur team: We refunded ₦800.24 Dec, 12:00 PM");
  });

  it("says so when there are none, and when they could not be read", async () => {
    show();
    expect(await screen.findByText("Nothing yet. What you ask our team, and our answers, show up here.")).toBeTruthy();
    cleanup();
    api.support.mine.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops. Check your connection and try again."));
    show();
    expect(await screen.findByText("We couldn't reach Yummy Chops. Check your connection and try again.")).toBeTruthy();
    requests = [request];
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Our team is on it")).toBeTruthy();
  });

  it("are not asked for before somebody is signed in, and need the sign-in that ended", async () => {
    auth.user = null;
    show();
    expect(api.support.mine).not.toHaveBeenCalled();
    cleanup();
    auth.guestError = new Error("offline");
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Try again" }));
    expect(auth.retryGuest).toHaveBeenCalledTimes(1);
    cleanup();
    auth.sessionEnded = true;
    show();
    expect((await screen.findByRole("link", { name: "Sign in again" })).getAttribute("href")).toBe("/login?next=%2Fsupport");
  });

  it("a person is one tap away", () => {
    show();
    expect(screen.getByRole("link", { name: /Talk to a person/ }).getAttribute("href")).toBe("/support/new");
    expect(screen.queryByText(/ticket/i)).toBeNull(); // our own word, not the customer's
  });
});

describe("the ways to reach us", () => {
  it("offers the real customer-care email while WhatsApp and phone are still coming soon", async () => {
    support = { whatsapp: "", phone: "", email: "customercare@yummy247.com", hours: "Every day, 8am to 10pm", placeholders: true };
    show();
    const email = await screen.findByRole("link", { name: /customercare@yummy247\.com/ });
    expect(email.getAttribute("href")).toBe("mailto:customercare@yummy247.com");
    expect(screen.getAllByText("Coming soon. Write to our team here for now.")).toHaveLength(2);
    expect(screen.queryByRole("link", { name: /WhatsApp/ })).toBeNull();
    expect(screen.queryByRole("link", { name: /Call us/ })).toBeNull();
  });

  it("says nothing is coming soon before it knows", async () => {
    let answer = () => {};
    publicConfig.mockImplementationOnce(() => new Promise((done) => { answer = () => done({ support }); }));
    show();
    expect(await screen.findByText(/^Nothing yet\./)).toBeTruthy(); // the rest of the page is there
    expect(screen.queryByText(/Coming soon/)).toBeNull();
    answer();
    expect(await screen.findAllByText(/^Coming soon/)).toHaveLength(2);
  });

  it("when they can't be read it says so, keeps the e-mail address and our team, and tries again", async () => {
    support = { whatsapp: "+234 812 345 6789", phone: "", email: "customercare@yummy247.com", hours: "", placeholders: true };
    publicConfig.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops. Check your connection and try again."));
    show();
    const said = await screen.findByText("Our phone number and WhatsApp are not here yet. We couldn't reach Yummy Chops. Check your connection and try again.");
    expect(screen.queryByText(/Coming soon/)).toBeNull();
    expect(screen.getByRole("link", { name: /^Email/ }).getAttribute("href")).toBe("mailto:customercare@yummy247.com");
    expect(screen.getByRole("link", { name: /Talk to a person/ }).getAttribute("href")).toBe("/support/new");
    fireEvent.click(within(said.parentElement!).getByRole("button", { name: "Try again" }));
    expect((await screen.findByRole("link", { name: /WhatsApp/ })).getAttribute("href")).toBe("https://wa.me/2348123456789");
    expect(screen.queryByText(/not here yet/)).toBeNull();
  });

  it("links every contact once all three exist", async () => {
    support = { whatsapp: "+234 812 345 6789", phone: "+234 1 234 5678", email: "customercare@yummy247.com", hours: "", placeholders: false };
    show();
    await waitFor(() => expect(screen.getByRole("link", { name: /WhatsApp/ }).getAttribute("href")).toBe("https://wa.me/2348123456789"));
    expect(screen.getByRole("link", { name: /Call us/ }).getAttribute("href")).toBe("tel:+23412345678");
    expect(screen.queryByText(/Coming soon/)).toBeNull();
  });
});
