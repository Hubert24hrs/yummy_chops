import { cleanup, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, expect, it, vi } from "vitest";

const publicConfig = vi.fn();
vi.mock("@/lib/server-api", () => ({
  serverApi: { catalog: { publicConfig: () => publicConfig() } },
  safe: async (p: Promise<unknown>) => { try { return { data: await p, error: null }; } catch { return { data: null, error: "Unavailable" }; } },
}));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: ReactNode }) => <a href={href}>{children}</a> }));

const { default: HelpPage } = await import("./page");
afterEach(cleanup);

it("says how to pay, and that refunds go back the same way", async () => {
  publicConfig.mockResolvedValueOnce({});
  render(await HelpPage());
  expect(screen.getByText("How do I pay?")).toBeTruthy();
  expect(screen.getByText(/^By card, bank transfer or USSD on a secure payment page\./)).toBeTruthy();
  expect(screen.getByText(/Approved refunds go back the way you paid\.$/)).toBeTruthy();
});

it("says until when an order can be cancelled, and when a refund needs a bank account", async () => {
  publicConfig.mockResolvedValueOnce({});
  render(await HelpPage());
  const answer = (question: string) => screen.getByText(question).nextElementSibling?.textContent;
  expect(answer("Can I cancel?")).toMatch(/until the shop accepts it, a package until a rider takes it\. If we find no rider for a long time we tell you, and you can cancel then too\. Each time you get back everything you paid\./);
  expect(answer("When do I get my refund?")).toMatch(/If the bank can't tell which account you paid from, we ask you there for your bank account/);
  expect(answer("What if the shop can't fulfil my order?")).toMatch(/nothing is replaced without your yes: you can take what the shop offers instead, leave it out, or cancel the order\./);
  expect(answer("What is the delivery code?")).toMatch(/If you collect the order yourself, show the shop your pickup code\.$/);
  expect(screen.getByRole("link", { name: "write to our team" }).getAttribute("href")).toBe("/support/new");
});

it("explains the fees with the rates of the settings, not rates typed into the page", async () => {
  publicConfig.mockResolvedValueOnce({ fees_text: "A 4% service fee applies." });
  render(await HelpPage());
  expect(screen.getByText("How are fees calculated?")).toBeTruthy();
  expect(screen.getByText("A 4% service fee applies.")).toBeTruthy();
});

it("names no rate when the settings can't be read", async () => {
  publicConfig.mockRejectedValueOnce(new Error("offline"));
  render(await HelpPage());
  expect(screen.getByText(/^Delivery fees depend on distance/).textContent).not.toMatch(/\d/);
});
