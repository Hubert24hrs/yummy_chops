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
