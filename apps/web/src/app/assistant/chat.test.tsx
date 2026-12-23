import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

const agents = { chat: vi.fn(async () => ({ thread_id: "t1", status: "ok", reply: "Jollof with chicken.", cards: [], approval: null })), approve: vi.fn() };
const api = { me: { addresses: vi.fn(async () => [] as object[]) } };
vi.mock("@/lib/api", () => ({ useApi: () => api, useAgentsApi: () => agents }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: { uid: "u1" }, loading: false }) }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams({ q: "Tell me about the Jollof rice from Mama Put." }),
  usePathname: () => "/assistant",
}));
vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a>,
}));

const { Chat, ReplyText } = await import("./chat");
const { LocationProvider } = await import("@/lib/location");

beforeAll(() => {
  Element.prototype.scrollIntoView ??= () => undefined; // not in jsdom
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("Ask Yummy with a question in the link", () => {
  it("puts the question in the message box and sends it only when the customer presses Send", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><LocationProvider><Chat /></LocationProvider></QueryClientProvider>);
    const box = screen.getByLabelText("Message") as HTMLInputElement;
    expect(box.value).toBe("Tell me about the Jollof rice from Mama Put.");
    await waitFor(() => expect(api.me.addresses).toHaveBeenCalled());
    await new Promise((done) => setTimeout(done, 50));
    expect(agents.chat).not.toHaveBeenCalled(); // opening the link says nothing to Yummy

    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(agents.chat).toHaveBeenCalledTimes(1));
    expect(agents.chat).toHaveBeenCalledWith(expect.objectContaining({ message: "Tell me about the Jollof rice from Mama Put.", channel: "web" }));
    expect(await screen.findByText("Jollof with chicken.")).toBeTruthy();
  });

  it("keeps working in browsers whose scrollIntoView returns a promise, as Chrome's now does", async () => {
    // An effect that returned that promise gave React a "clean-up" that is not a function: the page crashed
    // ("destroy is not a function", "This page couldn't load") as soon as the customer sent a message.
    const original = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = () => Promise.resolve() as unknown as void;
    try {
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      render(<QueryClientProvider client={qc}><LocationProvider><Chat /></LocationProvider></QueryClientProvider>);
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
      expect(await screen.findByText("Jollof with chicken.")).toBeTruthy();
      expect(screen.getByLabelText("Message")).toBeTruthy();
    } finally {
      Element.prototype.scrollIntoView = original;
    }
  });
});

describe("Yummy's replies", () => {
  it("show its **bold**, lists and headings as formatting, not as asterisks", () => {
    const reply = "We deliver in **Lagos** and **Enugu**:\n\n*   🍔 **Order Food:** meals\n- 💊 **Pharmacy:** medicines\n\n### Next\nWhat would you like?";
    const { container } = render(<ReplyText text={reply} />);
    expect(container.textContent).not.toContain("*");
    expect(container.textContent).not.toContain("#");
    expect([...container.querySelectorAll("strong")].map((b) => b.textContent)).toEqual(["Lagos", "Enugu", "Order Food:", "Pharmacy:"]);
    expect(container.querySelectorAll("ul > li")).toHaveLength(2);
    expect(screen.getByText("Next").className).toContain("font-bold");
    expect(screen.getByText("What would you like?")).toBeTruthy();
  });

  it("never turns the model's text into HTML", () => {
    const { container } = render(<ReplyText text={'<img src=x onerror="alert(1)"> **<b>hi</b>**'} />);
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("b")).toBeNull();
    expect(container.textContent).toContain('<img src=x onerror="alert(1)">');
  });

  it("leaves a lone ** and sums alone", () => {
    const { container } = render(<ReplyText text="2 ** 3 is 8, and 4 * 5 is 20" />);
    expect(container.textContent).toBe("2 ** 3 is 8, and 4 * 5 is 20");
  });
});
