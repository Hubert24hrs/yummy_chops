import { cleanup, render, screen, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

// Paystack's merchant terms ask the website for the business name, what is sold, a return and refund policy, contacts,
// an address and a delivery policy. What only the owner can give or decide is in lib/legal.ts: until all of it is there
// and approved, visitors must see neither a draft nor a blank.
vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: ReactNode }) => <a href={href}>{children}</a>,
}));
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams() }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: null, isGuest: false }) }));
vi.mock("@/components/when-open", () => ({ WhenOpen: () => null })); // asks the server
const publicConfig = vi.fn(async (): Promise<unknown> => ({ fees_text: "A 4% service fee applies, at least ₦100." }));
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
const { default: PrivacyPage } = await import("./privacy/page");
const { default: DeleteAccountPage } = await import("./delete-account/page");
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

  it("the fees are the ones of the settings, and no amount is named when they can't be read", async () => {
    complete();
    render(await TermsPage());
    expect(text()).toContain("The current amounts for orders from shops: A 4% service fee applies, at least ₦100.");
    cleanup();
    publicConfig.mockRejectedValueOnce(new Error("offline"));
    render(await TermsPage());
    expect(text()).not.toMatch(/₦|\d%|current amounts/);
  });

  it("everything is paid by card, bank transfer or USSD, and refunded the same way", async () => {
    complete();
    render(await TermsPage());
    expect(text()).toContain("You pay by card, bank transfer or USSD on the secure payment page of our payment provider, Paystack");
    expect(text()).toContain("Nothing is charged by itself: we remind you once before the period ends, and you renew by paying again.");
    render(await RefundsPage());
    expect(text()).toContain("Every refund goes back the way you paid.");
    for (const page of [await DeliveryPage(), await HelpPage(), <PrivacyPage key="privacy" />, <DeleteAccountPage key="delete" />]) render(page);
    expect(text()).not.toMatch(/wallet|pay[ -]on[ -]delivery|cash on delivery|in cash|cash collection|auto-renew/i);
  });

  it("a refund may need a bank account, what is sold out is never replaced without a yes, and without a rider one can cancel", async () => {
    complete();
    render(await RefundsPage());
    expect(text()).toContain("If the bank cannot tell which account that was, we ask you for your bank account.");
    expect(text()).toContain("You see the name the bank has for that account before you say yes.");
    expect(text()).toContain("If only something in your order is sold out, nothing is replaced without your yes.");
    expect(text()).toContain("If we find no rider: when we have looked for a long time, we tell you.");
    cleanup();
    render(await DeliveryPage());
    expect(text()).toContain("you can keep waiting, or cancel the order yourself and get back everything you paid.");
  });

  it("they use the words of the app and the website", async () => {
    complete();
    for (const page of [...PAGES.map((p) => p.page()), HelpPage(), <PrivacyPage key="privacy" />, <DeleteAccountPage key="delete" />]) render(await page);
    expect(text()).not.toMatch(/Report an issue|\btickets?\b|—/);
  });

  it("the terms and the privacy policy say that one ID card is what we check of a rider", async () => {
    complete();
    render(await TermsPage());
    expect(text()).toContain("Our team checks every rider's ID card before they can deliver.");
    render(<PrivacyPage />);
    expect(text()).toContain("one ID card to check who you are (KYC)");
    expect(text()).not.toMatch(/guarantor|selfie|plate number/i);
  });

  it("a link to a section of a policy leads to a section that is there", async () => {
    complete();
    const sections: string[] = [];
    const found: string[] = [];
    for (const { href, page } of PAGES) {
      const { container } = render(await page());
      sections.push(...[...container.querySelectorAll("section[id]")].map((s) => `${href}#${s.id}`));
      found.push(...links().filter((to): to is string => !!to?.includes("#")));
      cleanup();
    }
    expect(found).toContain("/terms#fees");
    for (const to of found) expect(sections).toContain(to);
  });

  it("the refund policy says until when each kind of order can be cancelled", async () => {
    complete();
    render(await RefundsPage());
    const table = screen.getByRole("table");
    for (const [what, until] of [
      ["A paid order from a shop (food, pharmacy, beauty, groceries, foodstuff)", "Until the shop accepts it, and again when we have found no rider for a long time"],
      ["A package within the city", "Until a rider is assigned to it"],
      ["An interstate waybill", "Until a rider is assigned to collect it, or until you drop it off at the hub"],
      ["Yummy Chops Plus", "It ends by itself if you do not renew it"],
    ] as const) {
      const row = within(table).getByRole("row", { name: new RegExp(`^${what.replace(/[()]/g, "\\$&")}`) });
      expect(within(row).getByText(until)).toBeTruthy();
    }
  });
});
