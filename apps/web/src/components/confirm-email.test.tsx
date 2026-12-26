import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const auth = {
  user: null as { email: string | null; emailVerified?: boolean } | null,
  sendConfirmation: vi.fn(async () => undefined), checkConfirmation: vi.fn(async () => undefined),
};
vi.mock("@/lib/auth", async (orig) => ({ ...(await orig<typeof import("@/lib/auth")>()), useAuth: () => auth }));

const { ConfirmEmail } = await import("./confirm-email");
const card = () => <QueryClientProvider client={client}><ConfirmEmail /></QueryClientProvider>;
let client: QueryClient;

beforeEach(() => {
  client = new QueryClient();
  auth.user = { email: "ada@example.com", emailVerified: false };
  vi.clearAllMocks();
});
afterEach(cleanup);

describe("Confirm your e-mail", () => {
  it("sends the e-mail again, once for two presses, and says when it could not", async () => {
    auth.sendConfirmation.mockRejectedValueOnce(Object.assign(new Error("Firebase"), { code: "auth/too-many-requests" }))
      .mockRejectedValueOnce(new Error("Firebase"));
    render(card());
    expect(screen.getByRole("heading", { name: "Confirm your e-mail" })).toBeTruthy();
    expect(screen.getByText("ada@example.com")).toBeTruthy();
    const again = screen.getByRole("button", { name: "Send the e-mail again" });
    fireEvent.click(again);
    fireEvent.click(again);
    expect((await screen.findByRole("alert")).textContent).toBe("Too many tries. Wait a few minutes, then try again.");
    expect(auth.sendConfirmation).toHaveBeenCalledTimes(1);
    fireEvent.click(again);
    await waitFor(() => expect(screen.getByRole("alert").textContent).toBe("We couldn't send the e-mail. Please try again."));
    fireEvent.click(again);
    expect((await screen.findByRole("status")).textContent).toMatch(/^Sent\. Open the link in it/);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("looks when they are here and when they come back, and goes away once it is confirmed", () => {
    const page = render(card());
    expect(auth.checkConfirmation).toHaveBeenCalledTimes(1);
    page.rerender(card());
    expect(auth.checkConfirmation).toHaveBeenCalledTimes(1);
    fireEvent.focus(window);
    expect(auth.checkConfirmation).toHaveBeenCalledTimes(2);
    auth.user = { email: "ada@example.com", emailVerified: true };
    page.rerender(card());
    expect(screen.queryByRole("heading")).toBeNull();
    fireEvent.focus(window);
    expect(auth.checkConfirmation).toHaveBeenCalledTimes(2);
  });

  it("is not there for a guest or a phone number: they have no address", () => {
    auth.user = { email: null, emailVerified: false };
    render(card());
    expect(screen.queryByRole("heading")).toBeNull();
    expect(auth.checkConfirmation).not.toHaveBeenCalled();
  });
});
