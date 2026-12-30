import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

// Google Play needs a public privacy policy and a public page on deleting an account (ADR-0035). Deleting one is
// tested in components/delete-account.test.tsx.
vi.mock("next/link", () => ({
  default: ({ href, children, className }: { href: string; children: React.ReactNode; className?: string }) =>
    <a href={href} className={className}>{children}</a>,
}));

const auth = { user: null as object | null, isGuest: false };
vi.mock("@/lib/auth", () => ({ useAuth: () => auth }));
const search = { deleted: "" };
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(search) }));
vi.mock("@/components/when-open", () => ({ WhenOpen: () => null })); // asks the server

const { default: PrivacyPage } = await import("./privacy/page");
const { default: DeleteAccountPage } = await import("./delete-account/page");
const { Footer } = await import("@/components/footer");

afterEach(() => { cleanup(); search.deleted = ""; auth.user = null; });

describe("public pages", () => {
  it("the privacy policy covers what the platform collects, sharing, retention, rights, children and contact", () => {
    render(<PrivacyPage />);
    expect(screen.getByRole("heading", { level: 1, name: "Privacy policy" })).toBeTruthy();
    for (const name of ["What we collect", "Who we share it with", "How long we keep it", "Your rights", "Children"]) {
      expect(screen.getByRole("heading", { name })).toBeTruthy();
    }
    const text = document.body.textContent ?? "";
    for (const word of ["Nigeria Data Protection Act 2023", "Paystack", "never see or store your card number", "Firebase",
      "Vertex AI", "Google Maps", "background", "NIN", "under 13", "push notification"]) {
      expect(text).toContain(word);
    }
    expect(screen.getAllByRole("link", { name: "customercare@yummy247.com" })[0]!.getAttribute("href"))
      .toBe("mailto:customercare@yummy247.com");
    expect(screen.getByRole("link", { name: "How account deletion works" }).getAttribute("href")).toBe("/delete-account");
  });

  it("the privacy policy says who sees the photos and how long they stay, what a refund asks for, and what can be switched off", () => {
    render(<PrivacyPage />);
    const text = document.body.textContent ?? "";
    for (const words of [
      "your words, up to four photos you add", // a request to our team
      "only you can open the photos you sent, and only you and that rider the photo at the door",
      "but it does not get your photos", // the shop
      "A photo at the door: 60 days, or until you delete your account if that is sooner.",
      "What you wrote to our team, your photos and your rating: until you delete your account.",
      "we keep only the name of the bank and the last four digits",
      "your favourite shops, which news you want to get and how",
      "suggestions from your orders and preferences (under Food preferences) and the news you do not need (under Notices)",
      "scrambled marks of the phone number and e-mail address",
      "What you type at checkout stays in that tab of your browser until you have paid, sign out or close it.",
    ]) expect(text).toContain(words);
    // Nothing is sent for advertising, and suggestions are on until somebody switches them off: neither is called a consent.
    expect(text).not.toMatch(/marketing|With your consent|send you offers/i);
  });

  it("the deletion page gives the three ways and says what is erased and what is kept", () => {
    render(<DeleteAccountPage />);
    expect(screen.getByRole("heading", { level: 1, name: "Delete your Yummy Chops account" })).toBeTruthy();
    const text = document.body.textContent ?? "";
    expect(text).toContain("In the Yummy Chops app: open Profile, press Delete my account and confirm.");
    expect(text).toContain("On the website: sign in, open Profile, press Delete my account and confirm.");
    expect(screen.getByRole("link", { name: "sign in" }).getAttribute("href")).toBe("/login?next=/account");
    expect(screen.getByRole("heading", { name: "What we erase" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "What we keep, and for how long" })).toBeTruthy();
    expect(text).toContain("six years");
    expect(screen.getByRole("link", { name: "privacy policy" }).getAttribute("href")).toBe("/privacy");
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("the deletion page leads somebody who is signed in to Profile, not to the sign-in form", () => {
    auth.user = { uid: "u1" };
    render(<DeleteAccountPage />);
    expect(document.body.textContent).toContain("On the website: open Profile, press Delete my account and confirm.");
    expect(screen.getByRole("link", { name: "Profile" }).getAttribute("href")).toBe("/account");
    expect(screen.queryByRole("link", { name: "sign in" })).toBeNull();
  });

  it("the deletion page says when it is not possible yet, that what they wrote goes with its photos, and what stays of a block", () => {
    render(<DeleteAccountPage />);
    const waits = screen.getByRole("heading", { name: "When you have to wait a little" }).closest("section")!;
    expect([...waits.querySelectorAll("li")].map((li) => li.textContent)).toEqual([
      expect.stringMatching(/^an order that is not finished yet, or a group order/), expect.stringMatching(/^a refund that has not reached you/),
      expect.stringMatching(/^a payment page you opened in the last two hours/), expect.stringMatching(/^a request to ride or to sell/),
    ]);
    const erased = screen.getByRole("heading", { name: "What we erase" }).closest("section")!.textContent;
    expect(erased).toContain("Everything you wrote to our team, the photos you sent with it and your rating.");
    expect(erased).toContain("The photo a rider took at your door");
    expect(erased).toContain("your name, phone number, street, instructions, notes and allergies");
    const kept = screen.getByRole("heading", { name: "What we keep, and for how long" }).closest("section")!.textContent;
    expect(kept).toContain("A block, if we had to block the account, until we lift it: why we blocked it, without your name");
  });

  it("says it is done to someone who has just deleted their account", () => {
    search.deleted = "1";
    render(<DeleteAccountPage />);
    expect(screen.getByRole("status").textContent).toContain("Your account has been deleted");
  });

  it("the footer links to both pages", () => {
    render(<Footer />);
    expect(screen.getByRole("link", { name: "Privacy policy" }).getAttribute("href")).toBe("/privacy");
    expect(screen.getByRole("link", { name: "Delete your account" }).getAttribute("href")).toBe("/delete-account");
  });
});
