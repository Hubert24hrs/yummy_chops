import { ApiError, type MoneyCheck } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

/** As `GET /v1/admin/checks` answers. */
const run = (over: Partial<MoneyCheck>): MoneyCheck => ({
  id: "c1", kind: "daily", day: "2026-12-24", started_at: "2026-12-25T01:10:00.234141Z", finished_at: "2026-12-25T01:10:09.245893Z",
  checked: 1_200, changed: 0, errors: 0, differences: 0, details: [], ...over,
});
const BAD = run({
  id: "c2", day: "2026-12-23", started_at: "2026-12-24T01:10:00Z", finished_at: null, checked: 40, changed: 2, differences: 3, details: [
    { what: "payment_differs", text: "Paystack received ₦17,670 (YC-2); our books say ₦17,720, succeeded.", reference: "YC-2", order_id: "0f9e6fac4c6d", amount_kobo: 1_767_000 },
    { what: "unknown_refund", text: "Paystack refunded ₦500 of YC-3, and we know nothing about it.", reference: "YC-3", order_id: "77aa", order_code: "QM25VG" },
  ],
});
/** The sample of the server: its stand-in for a payment provider has no lists. */
const NOT_COMPARED = run({
  id: "c3", day: "2026-12-22", checked: 0, errors: 1, differences: 1,
  details: [{ what: "not_compared", text: "Local_sandbox could not be compared: the sandbox forgets every payment when the server stops" }],
});
let runs: MoneyCheck[] = [];
let permissions: string[] = [];
const api = {
  me: { get: vi.fn(async () => ({ uid: "fin-1", permissions })) },
  admin: {
    checks: vi.fn(async () => runs),
    runCheck: vi.fn(async (day: string) => run({ id: "new", day, checked: 1 })),
    alerts: vi.fn(async () => ({ items: [], counts: {} })),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: ReactNode }) => <a href={href}>{children}</a> }));

const { default: ChecksPage } = await import("./page");
function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(<QueryClientProvider client={qc}><ChecksPage /></QueryClientProvider>);
  return qc;
}
const card = async (name: string) => within(await screen.findByRole("article", { name }));

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-25T23:30:00Z") }); // half past midnight on the 26th in Lagos
  permissions = ["ledger:read", "refunds:approve"];
  runs = [run({}), BAD, NOT_COMPARED];
});
afterEach(() => { vi.useRealTimers(); cleanup(); vi.clearAllMocks(); });

describe("the checks", () => {
  it("say what matched, what did not in the server's words, and what could not be compared", async () => {
    show();
    const good = await card("24 Dec: 1,200 payments and refunds match.");
    for (const text of ["All good", "Compared 25 Dec, 2:10 AM"]) expect(good.getByText(text)).toBeTruthy();

    const bad = await card("23 Dec: 3 things don't match.");
    for (const text of [
      "Look at it", "Paystack received ₦17,670 (YC-2); our books say ₦17,720, succeeded.", "Paystack refunded ₦500 of YC-3, and we know nothing about it.",
      "1 more is not in this list.", "2 were not up to date in our books. The check put them right.", "Compared 24 Dec, 2:10 AM: 40 payments and refunds",
    ]) expect(bad.getByText(text)).toBeTruthy();
    expect(bad.getAllByRole("link").map((a) => [a.textContent, a.getAttribute("href")])).toEqual([["Order 0f9e6fac", "/orders/0f9e6fac4c6d"], ["Order #QM25VG", "/orders/77aa"]]);

    const none = await card("22 Dec: nothing could be compared."); // nobody knows yet whether something differs
    expect(none.getByText("Not compared")).toBeTruthy();
    expect(none.getByText(/the sandbox forgets every payment/)).toBeTruthy();
    expect(none.queryByText(/match/)).toBeNull();
  });

  it("say of a day that was compared in part only what is true", async () => {
    const part = { what: "not_compared", text: "Flutterwave could not be compared" };
    runs = [
      run({ id: "a", day: "2026-12-21", checked: 12, errors: 1, differences: 1, details: [part] }),
      run({ id: "b", day: "2026-12-20", checked: 12, errors: 1, differences: 2, details: [part, BAD.details[0]!] }),
    ];
    show();
    expect((await card("21 Dec: not everything could be compared.")).getByText("Not compared")).toBeTruthy();
    expect((await card("20 Dec: not everything could be compared.")).getByText("Not finished")).toBeTruthy();
  });

  it("don't call a day bad that is in order since it was checked again", async () => {
    runs = [run({ id: "later", checked: 0 }), run({ id: "before", differences: 1, details: undefined as never })];
    show();
    const later = await card("24 Dec: there was no payment and no refund to compare.");
    expect(later.getByText("All good")).toBeTruthy();
    expect(await later.findByRole("button")).toBeTruthy();
    const before = await card("24 Dec: 1 thing doesn't match.");
    expect(before.getByText("Checked again since then")).toBeTruthy();
    expect(before.queryByText("Look at it")).toBeNull();
    expect(before.queryByRole("button")).toBeNull();
  });

  it("can be asked for again, and say so when there is none", async () => {
    api.admin.checks.mockRejectedValueOnce(new ApiError(503, "unavailable", "The server is busy"));
    show();
    expect(await screen.findByText("The server is busy")).toBeTruthy();
    runs = [];
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("No check has run yet")).toBeTruthy();
  });

  it("say so when the list can't be read any more", async () => {
    const qc = show();
    await card("24 Dec: 1,200 payments and refunds match.");
    api.admin.checks.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    await act(() => qc.refetchQueries({ queryKey: ["checks"] }));
    expect(await screen.findByText(/This list can't be checked right now/)).toBeTruthy();
    expect(await card("24 Dec: 1,200 payments and refunds match.")).toBeTruthy();
  });
});

describe("a day", () => {
  it("is checked again once, and says how it is now", async () => {
    show();
    const again = await screen.findByRole("button", { name: "Check again: 23 Dec" });
    let answer: (run: MoneyCheck) => void = () => undefined;
    api.admin.runCheck.mockImplementationOnce(() => new Promise((done) => { answer = done; }));
    fireEvent.click(again);
    fireEvent.click(again);
    await waitFor(() => expect(again.getAttribute("aria-busy")).toBe("true"));
    for (const other of screen.getAllByRole<HTMLButtonElement>("button")) expect(other.disabled).toBe(true); // one at a time
    const fixed = run({ id: "c4", day: "2026-12-23", checked: 42 });
    runs = [fixed, ...runs];
    await act(async () => answer(fixed));
    expect((await screen.findByText("23 Dec: 42 payments and refunds match.", { selector: "p" })).getAttribute("role")).toBe("status");
    expect(api.admin.runCheck.mock.calls).toEqual([["2026-12-23"]]);
    expect((await card("23 Dec: 3 things don't match.")).getByText("Checked again since then")).toBeTruthy(); // the list was read again
  });

  it("without a check can be chosen, up to yesterday in Nigeria", async () => {
    show();
    const day = await screen.findByLabelText<HTMLInputElement>("Day");
    expect([day.value, day.max]).toEqual(["2026-12-25", "2026-12-25"]);
    const check = screen.getByRole<HTMLButtonElement>("button", { name: "Check again" });
    fireEvent.change(day, { target: { value: "" } });
    expect(check.disabled).toBe(true);
    fireEvent.change(day, { target: { value: "2026-06-01" } });
    const words = "Choose a day of the last two months, up to yesterday";
    api.admin.runCheck.mockRejectedValueOnce(new ApiError(422, "validation_failed", words, { field: "day" }));
    const before = api.admin.checks.mock.calls.length;
    fireEvent.click(check);
    expect(await screen.findByText(words)).toBeTruthy();
    await waitFor(() => expect(api.admin.checks.mock.calls.length).toBeGreaterThan(before)); // it can have run without our hearing of it
    fireEvent.change(day, { target: { value: "2026-12-20" } });
    fireEvent.click(check);
    expect(await screen.findByText("20 Dec: 1 payment or refund matches.")).toBeTruthy();
    expect(screen.queryByText(words)).toBeNull();
    expect(api.admin.runCheck.mock.calls).toEqual([["2026-06-01"], ["2026-12-20"]]);
  });

  it("can't be checked by a role that may only read", async () => {
    permissions = ["ledger:read"];
    show();
    await card("24 Dec: 1,200 payments and refunds match.");
    await act(() => new Promise((done) => setTimeout(done, 20)));
    expect(screen.queryAllByRole("button")).toEqual([]);
    expect(screen.queryByLabelText("Day")).toBeNull();
  });
});
