import { cleanup, render, screen, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

// Paystack's merchant terms ask the website for the business name, what is sold, a return and refund policy, contacts,
// an address and a delivery policy. What only the owner can give or decide is in lib/legal.ts: until all of it is there
// and approved, visitors must see neither a draft nor a blank.
vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: ReactNode }) => <a href={href}>{children}</a>,
}));
const config = {
  fees_text: "A 4% service fee applies.",
  cash_on_delivery: { max_kobo: 4_000_000, fee_text: "2% of the amount" },
  pay_on_delivery: { enabled: true, max_order_kobo: 2_000_000 },
  wallet: { enabled: true, min_topup_kobo: 50_000, max_topup_kobo: 8_000_000, max_balance_kobo: 20_000_000 },
};
const publicConfig = vi.fn(async (): Promise<unknown> => config);
vi.mock("@/lib/server-api", () => ({
  serverApi: { catalog: { publicConfig: () => publicConfig() } },
  safe: async (p: Promise<unknown>) => { try { return { data: await p, error: null }; } catch { return { data: null, error: "Unavailable" }; } },
}));

const { APPROVED_ON, BUSINESS, DECISION_NAMES, DECISIONS, EFFECTIVE_FROM, openPoints, policiesReady } = await import("@/lib/legal");
const { policyMetadata } = await import("@/components/legal");
const { default: TermsPage } = await import("./terms/page");
const { default: RefundsPage } = await import("./refunds/page");
const { default: DeliveryPage } = await import("./delivery/page");
const { default: HelpPage } = await import("./help/page");
const { Footer } = await import("@/components/footer");

const PAGES = [
  { name: "Terms of Service", page: () => TermsPage(), href: "/terms" },
  { name: "Refund and cancellation policy", page: () => RefundsPage(), href: "/refunds" },
  { name: "Delivery policy", page: () => DeliveryPage(), href: "/delivery" },
] as const;
const given = { business: { ...BUSINESS }, decisions: { ...DECISIONS }, from: EFFECTIVE_FROM.date, approved: APPROVED_ON.date };
const text = () => document.body.textContent ?? "";
const links = () => screen.getAllByRole("link").map((a) => a.getAttribute("href"));

/** As if the owner had given and approved everything. */
function complete() {
  Object.assign(BUSINESS, { legalName: "Example Foods Limited", rcNumber: "RC 000000", address: "1 Example Street, Lagos", phone: "+234 000 000 0000" });
  for (const key of Object.keys(DECISION_NAMES) as (keyof typeof DECISION_NAMES)[]) DECISIONS[key] = `The rule on ${key}.`;
  EFFECTIVE_FROM.date = "1 February 2027";
  APPROVED_ON.date = "30 January 2027";
}

/** Nothing given, whatever lib/legal.ts holds by the time this runs. */
function nothing() {
  Object.assign(BUSINESS, { legalName: null, rcNumber: null, address: null, phone: null });
  for (const key of Object.keys(DECISIONS) as (keyof typeof DECISIONS)[]) DECISIONS[key] = null;
  EFFECTIVE_FROM.date = null;
  APPROVED_ON.date = null;
}

afterEach(() => {
  cleanup();
  Object.assign(BUSINESS, given.business);
  Object.assign(DECISIONS, given.decisions);
  EFFECTIVE_FROM.date = given.from;
  APPROVED_ON.date = given.approved;
});

describe("the customer policies", () => {
  for (const { name, page } of PAGES) {
    it(`${name}: while anything is open, visitors see a short note and no draft`, async () => {
      complete();
      APPROVED_ON.date = null; // everything given, but not approved yet
      expect(openPoints()).toEqual(["the owner's approval, after a lawyer has read them"]);
      render(await page());
      expect(screen.getByRole("heading", { level: 1, name })).toBeTruthy();
      expect(text()).toContain("We are finalising this policy");
      expect(text()).not.toMatch(/\[|draft|Example Foods/i);
      expect(links()).toEqual(["/help", "/privacy", "mailto:customercare@yummy247.com"]);
    });

    it(`${name}: complete and approved, it shows the business, its date and no gap`, async () => {
      complete();
      render(await page());
      expect(text()).toContain("In effect from 1 February 2027");
      for (const fact of ["Example Foods Limited", "RC 000000", "1 Example Street, Lagos", "+234 000 000 0000"]) expect(text()).toContain(fact);
      expect(text()).not.toMatch(/\[|draft|To be (added|decided)/i);
    });
  }

  it("each rule of the owner is printed on exactly one page", async () => {
    complete();
    for (const { page } of PAGES) render(await page());
    for (const key of Object.keys(DECISION_NAMES)) expect(text().split(`The rule on ${key}.`)).toHaveLength(2);
  });

  it("search engines, the footer and the help centre show them only once they are final", async () => {
    nothing();
    expect(openPoints()).toHaveLength(4 + Object.keys(DECISION_NAMES).length + 2);
    expect(policyMetadata("/terms", "Terms", "…").robots).toEqual({ index: false });
    render(<Footer />);
    expect(links()).toContain("/help#terms");
    expect(links()).not.toContain("/terms");
    cleanup();
    render(await HelpPage());
    expect(text()).toContain("Our full terms will be here before we open for orders");
    expect(links()).not.toContain("/terms");
    cleanup();

    complete();
    expect(policiesReady()).toBe(true);
    expect(policyMetadata("/terms", "Terms", "…").robots).toBeUndefined();
    render(<Footer />);
    for (const { href } of PAGES) expect(links()).toContain(href);
    cleanup();
    render(await HelpPage());
    for (const { href } of PAGES) expect(links()).toContain(href);
  });

  it("the amounts are the ones of the settings, and none is named when they can't be read", async () => {
    complete();
    render(await TermsPage());
    for (const words of ["A 4% service fee applies.", "currently 2% of the amount", "currently up to ₦20,000", "between ₦500 and ₦80,000",
      "holds at most ₦200,000", "currently up to ₦40,000 per package"]) expect(text()).toContain(words);
    cleanup();
    publicConfig.mockRejectedValueOnce(new Error("offline"));
    render(await TermsPage());
    expect(text()).not.toMatch(/₦|currently/);
  });

  it("the refund policy says until when each kind of order can be cancelled", async () => {
    complete();
    render(await RefundsPage());
    const table = screen.getByRole("table");
    for (const [what, until] of [
      ["A paid order from a shop (food, pharmacy, beauty, groceries, foodstuff)", "Until the shop accepts it"],
      ["A package within the city", "Until a rider is assigned to it"],
      ["An interstate waybill", "Until a rider is assigned to collect it, or until you drop it off at the hub"],
      ["Yummy Chops Plus", "Any time: turn off auto-renew"],
    ] as const) {
      const row = within(table).getByRole("row", { name: new RegExp(`^${what.replace(/[()]/g, "\\$&")}`) });
      expect(within(row).getByText(until)).toBeTruthy();
    }
  });
});
