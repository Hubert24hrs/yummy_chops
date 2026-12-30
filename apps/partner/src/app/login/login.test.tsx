import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const auth = { signIn: vi.fn(async () => undefined), signInWithGoogle: vi.fn(async () => undefined), sendPasswordReset: vi.fn(async (_email: string) => undefined) };
const goTo = vi.fn();
vi.mock("@/lib/auth", () => ({ authErrorMessage: (_: unknown, google: boolean) => (google ? "Google said no" : "no"), useAuth: () => auth }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace: goTo }) }));

const { default: LoginPage } = await import("./page");
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("signing in", () => {
  it("shows a new business the way to the page where it registers", () => {
    render(<LoginPage />);
    expect(screen.getByRole("link", { name: "Register it on the Yummy Chops website" }).getAttribute("href")).toBe("https://yummy247.com/partner-with-us");
  });

  it("emails a link to someone who forgot their password", async () => {
    render(<LoginPage />);
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: " owner@example.com " } });
    fireEvent.click(screen.getByRole("button", { name: "Forgot password?" }));
    await waitFor(() => expect(auth.sendPasswordReset).toHaveBeenCalledWith("owner@example.com"));
    expect((await screen.findByRole("status")).textContent).toContain("If owner@example.com has an account");
    expect(auth.signIn).not.toHaveBeenCalled();
  });

  it("lets an owner in who made the account with Google on our website, and asks for no password", async () => {
    render(<LoginPage />);
    auth.signInWithGoogle.mockRejectedValueOnce(new Error("closed"));
    fireEvent.click(screen.getByRole("button", { name: "Continue with Google" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Google said no");
    expect(goTo).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Continue with Google" }));
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("/"));
    expect(screen.queryByRole("alert")).toBeNull();
    expect(auth.signIn).not.toHaveBeenCalled();
  });
});
