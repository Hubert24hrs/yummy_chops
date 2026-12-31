import { ApiError, type CustomerRow } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a> }));

const ada: CustomerRow = { uid: "c1", name: "Ada Obi", phone: "+2348011111111", email: "ada@example.com", since: "2026-03-04T09:00:00Z", blocked: false };
const guest: CustomerRow = { uid: "c2", name: null, phone: "08022222222", email: null, since: null, blocked: true };
const deleted: CustomerRow = { uid: "c3", name: null, phone: null, email: null, since: null, blocked: true };
const searchCustomers = vi.fn(async (_q: string): Promise<CustomerRow[]> => [ada, guest, deleted]);
vi.mock("@/lib/api", () => ({ useApi: () => ({ admin: { searchCustomers } }) }));

const { default: CustomersPage } = await import("./page");
const memory = () => new QueryClient({ defaultOptions: { queries: { retry: false } } });
const show = (qc = memory()) => { render(<QueryClientProvider client={qc}><CustomersPage /></QueryClientProvider>); return qc; };
const field = () => screen.getByLabelText<HTMLInputElement>("Find a customer");
const type = (value: string) => fireEvent.change(field(), { target: { value } });
const button = () => screen.getByRole<HTMLButtonElement>("button", { name: "Search" });
const look = (value: string) => { type(value); fireEvent.submit(field().form!); };

afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("finding a customer", () => {
  it("shows who was found and how to call them, whom we have blocked, and the block that outlived its account", async () => {
    show();
    look("  ada ");
    expect((await screen.findByText("Found 3 customers for “ada”")).closest('[role="status"]')).toBeTruthy();
    expect(searchCustomers.mock.calls).toEqual([["ada"]]);
    expect(screen.getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      "Ada Obi Call +2348011111111ada@example.comWith us since 4 Mar 2026", "A customer without a nameBlocked Call 08022222222", "Deleted account, still blocked",
    ]);
    expect(screen.getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual(["/customers/c1", "tel:+2348011111111", "/customers/c2", "tel:08022222222", "/customers/c3"]);
  });

  it("keeps what was typed out of the page's address and the browser's memory", async () => {
    const [address, steps] = [window.location.href, window.history.length];
    show();
    look("+2348011111111");
    await screen.findByText(/^Found 3 customers/);
    expect([window.location.href, window.history.length]).toEqual([address, steps]);
    expect([field().name, field().autocomplete, field().form!.method]).toEqual(["", "off", "get"]); // sent by the page itself, never by the browser
    expect(document.body.innerHTML).not.toMatch(/href="(?!tel:)[^"]*2348011111111/);
  });

  it("needs two letters, and asks the server once for one press", async () => {
    show();
    expect(button().disabled).toBe(true);
    look(" a ");
    expect(searchCustomers).not.toHaveBeenCalled();
    type("ad");
    fireEvent.click(button());
    fireEvent.click(button());
    fireEvent.submit(field().form!);
    await screen.findByText("Found 3 customers for “ad”");
    expect(searchCustomers).toHaveBeenCalledTimes(1);
  });

  it("says when it was nobody, and when there may be more", async () => {
    searchCustomers.mockResolvedValueOnce([]);
    show();
    look("zz");
    expect(await screen.findByText("Nobody found for “zz”")).toBeTruthy();
    expect(screen.queryByRole("list")).toBeNull();
    searchCustomers.mockResolvedValueOnce(Array.from({ length: 20 }, (_, i) => ({ ...ada, uid: `c${i}` })));
    look("ada");
    expect(await screen.findByText("Found 20 customers for “ada”")).toBeTruthy();
    expect(screen.getByText(/^These are the first 20\. There may be more/)).toBeTruthy();
    searchCustomers.mockResolvedValueOnce([ada]);
    look("ada obi");
    expect(await screen.findByText("Found 1 customer for “ada obi”")).toBeTruthy();
    expect(screen.queryByText(/There may be more/)).toBeNull();
  });

  it("shows why it did not work instead of somebody else's results, and tries again", async () => {
    show();
    look("ada");
    await screen.findByText("Found 3 customers for “ada”");
    searchCustomers.mockRejectedValueOnce(new ApiError(429, "rate_limited", "Too many tries. Please wait a moment."));
    look("bola");
    expect(await screen.findByText("Too many tries. Please wait a moment.")).toBeTruthy();
    expect(screen.queryByText("Ada Obi")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Found 3 customers for “bola”")).toBeTruthy();
    expect(searchCustomers.mock.calls).toEqual([["ada"], ["bola"], ["bola"]]);
  });

  it("has the last result again when somebody comes back, without another search; nothing for the next person who signs in", async () => {
    const qc = show();
    look("ada");
    await screen.findByText("Found 3 customers for “ada”");
    cleanup();
    show(qc);
    expect(screen.getByText("Found 3 customers for “ada”")).toBeTruthy();
    expect(field().value).toBe("ada");
    expect(searchCustomers).toHaveBeenCalledTimes(1);
    cleanup();
    qc.clear(); // what lib/auth.tsx does when somebody else, or nobody, is signed in
    show(qc);
    expect(field().value).toBe("");
    await waitFor(() => expect(screen.queryByText(/^Found/)).toBeNull());
  });
});
