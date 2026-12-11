import { ApiError } from "@gudmeal/api-client";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// Google Play needs a public privacy policy and a public page on deleting an account, and account deletion in
// the app and on the website (ADR-0035).
vi.mock("next/link", () => ({
  default: ({ href, children, className }: { href: string; children: React.ReactNode; className?: string }) =>
    <a href={href} className={className}>{children}</a>,
}));

const auth = { signOut: vi.fn(async () => undefined) };
vi.mock("@/lib/auth", () => ({ useAuth: () => auth }));
const api = { me: { deleteAccount: vi.fn(async (): Promise<{ deleted: boolean }> => ({ deleted: true })) } };
const agents = { deleteAllThreads: vi.fn(async () => undefined) };
vi.mock("@/lib/api", () => ({ useApi: () => api, useAgentsApi: () => agents }));

const { default: PrivacyPage } = await import("./privacy/page");
const { default: DeleteAccountPage } = await import("./delete-account/page");
const { DeleteAccount } = await import("@/components/delete-account");
const { Footer } = await import("@/components/footer");

afterEach(cleanup);
beforeEach(() => vi.clearAllMocks());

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

  it("the deletion page gives the three ways and says what is erased and what is kept", () => {
    render(<DeleteAccountPage />);
    expect(screen.getByRole("heading", { level: 1, name: "Delete your Yummy Chops account" })).toBeTruthy();
    const text = document.body.textContent ?? "";
    expect(text).toContain("Profile, press Delete my account");
    expect(text).toContain("Account, press Delete my account");
    expect(screen.getByRole("heading", { name: "What we erase" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "What we keep, and for how long" })).toBeTruthy();
    expect(text).toContain("six years");
    expect(screen.getByRole("link", { name: "privacy policy" }).getAttribute("href")).toBe("/privacy");
  });

  it("the footer links to both pages", () => {
    render(<Footer />);
    expect(screen.getByRole("link", { name: "Privacy policy" }).getAttribute("href")).toBe("/privacy");
    expect(screen.getByRole("link", { name: "Delete your account" }).getAttribute("href")).toBe("/delete-account");
  });
});

describe("Delete my account", () => {
  it("asks to confirm, deletes the chats and the account, then signs out", async () => {
    render(<DeleteAccount />);
    fireEvent.click(screen.getByRole("button", { name: "Delete my account" }));
    expect(api.me.deleteAccount).not.toHaveBeenCalled();
    expect(screen.getByText(/We keep the record of past orders and payments/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Yes, delete my account" }));
    await waitFor(() => expect(auth.signOut).toHaveBeenCalled());
    expect(agents.deleteAllThreads).toHaveBeenCalled();
    expect(api.me.deleteAccount).toHaveBeenCalled();
    expect(within(screen.getByRole("status")).getByText("Your account has been deleted")).toBeTruthy();
  });

  it("shows the API's reason when it refuses, and stays signed in", async () => {
    api.me.deleteAccount.mockRejectedValueOnce(
      new ApiError(409, "conflict", "Your Yummy Chops wallet still has money in it. Please spend it first."),
    );
    render(<DeleteAccount />);
    fireEvent.click(screen.getByRole("button", { name: "Delete my account" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, delete my account" }));
    expect((await screen.findByRole("alert")).textContent).toContain("wallet still has money");
    expect(auth.signOut).not.toHaveBeenCalled();
  });

  it("can be called off", () => {
    render(<DeleteAccount />);
    fireEvent.click(screen.getByRole("button", { name: "Delete my account" }));
    fireEvent.click(screen.getByRole("button", { name: "Keep my account" }));
    expect(screen.getByRole("button", { name: "Delete my account" })).toBeTruthy();
    expect(api.me.deleteAccount).not.toHaveBeenCalled();
  });
});
