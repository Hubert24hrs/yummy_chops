import type { MyTicket, SupportContacts } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

let support: SupportContacts;
let user: { uid: string } | null = null;
let query = "";
let tickets: MyTicket[] = [];
const api = {
  orders: { list: async () => [], get: async (id: string) => ({ id, short_code: "GM12AB", restaurant_name: "Jollof Junction" }) },
  support: { mine: async () => tickets, open: vi.fn(async (_body: Record<string, unknown>) => ({})) },
};
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user, loading: false }) }));
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(query) }));
vi.mock("@/lib/api", () => ({
  publicApi: { catalog: { publicConfig: async () => ({ support }) } },
  useApi: () => api,
}));
vi.mock("next/link", () => ({
  default: ({ href, children, className }: { href: string; children: React.ReactNode; className?: string }) => (
    <a href={href} className={className}>{children}</a>
  ),
}));

const { default: SupportPage } = await import("./page");

function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}><SupportPage /></QueryClientProvider>);
}

afterEach(cleanup);

describe("a signed-in customer", () => {
  beforeEach(() => {
    support = { whatsapp: "", phone: "", email: "customercare@yummy247.com", hours: "", placeholders: true };
    user = { uid: "u1" };
    query = "";
    tickets = [];
    api.support.open.mockClear();
  });
  afterEach(() => { user = null; query = ""; tickets = []; });

  // "Our team replies in the app": until the audit of 24 December 2026 the answer was shown nowhere.
  it("sees their tickets with the team's answer", async () => {
    const base = { order_id: null, category: "missing_item", created_at: "2026-12-24T10:00:00Z", updated_at: "2026-12-24T11:00:00Z" };
    tickets = [
      { ...base, id: "t1", description: "The plantain was missing", status: "resolved", resolution: "Sorry! We have refunded ₦800 to your wallet." },
      { ...base, id: "t2", description: "Nobody came", status: "open", resolution: null },
    ];
    show();
    expect(await screen.findByText("Sorry! We have refunded ₦800 to your wallet.")).toBeTruthy();
    expect(screen.getByText("Resolved")).toBeTruthy();
    expect(screen.getByText("Waiting for our team")).toBeTruthy();
  });

  it("comes from an order with that order already chosen", async () => {
    query = "order=o-77";
    show();
    fireEvent.change(await screen.findByLabelText("What happened?"), { target: { value: "The rider went to the wrong gate" } });
    expect(await screen.findByRole("option", { name: "#GM12AB · Jollof Junction" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Send to support" }));
    await waitFor(() => expect(api.support.open).toHaveBeenCalled());
    expect(api.support.open.mock.calls[0]?.[0]).toMatchObject({ order_id: "o-77", description: "The rider went to the wrong gate" });
  });
});

describe("support page", () => {
  it("offers the real customer-care email while WhatsApp and phone are still coming soon", async () => {
    support = { whatsapp: "", phone: "", email: "customercare@yummy247.com", hours: "Every day, 8am to 10pm", placeholders: true };
    show();
    const email = await screen.findByRole("link", { name: /customercare@yummy247\.com/ });
    expect(email.getAttribute("href")).toBe("mailto:customercare@yummy247.com");
    expect(screen.getAllByText("Coming soon. Use Yummy or open a ticket for now.")).toHaveLength(2);
    expect(screen.queryByRole("link", { name: /WhatsApp/ })).toBeNull();
    expect(screen.queryByRole("link", { name: /Call us/ })).toBeNull();
  });

  it("links every contact once all three exist", async () => {
    support = { whatsapp: "+234 812 345 6789", phone: "+234 1 234 5678", email: "customercare@yummy247.com", hours: "", placeholders: false };
    show();
    expect((await screen.findByRole("link", { name: /WhatsApp/ })).getAttribute("href")).toBe("https://wa.me/2348123456789");
    expect(screen.getByRole("link", { name: /Call us/ }).getAttribute("href")).toBe("tel:+23412345678");
    expect(screen.queryByText("Coming soon. Use Yummy or open a ticket for now.")).toBeNull();
  });
});
