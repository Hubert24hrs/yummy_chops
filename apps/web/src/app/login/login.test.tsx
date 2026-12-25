import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const auth = { signIn: vi.fn(), signUp: vi.fn(async () => undefined), signInWithGoogle: vi.fn(), sendPasswordReset: vi.fn(async (_email: string) => undefined) };
const replace = vi.fn();
vi.mock("@/lib/auth", async (orig) => ({ authErrorMessage: (await orig<typeof import("@/lib/auth")>()).authErrorMessage, useAuth: () => auth }));
vi.mock("@/lib/api", () => ({ useApi: () => ({ me: { addresses: async () => [{ id: "a1" }] } }) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace }), useSearchParams: () => new URLSearchParams() }));

const { default: LoginPage } = await import("./page");

beforeEach(() => { vi.clearAllMocks(); render(<LoginPage />); });
afterEach(cleanup);
const email = (value: string) => fireEvent.change(screen.getByLabelText("Email"), { target: { value } });

describe("signing in", () => {
  it("emails a link to someone who forgot their password", async () => {
    fireEvent.click(screen.getByRole("button", { name: "Forgot password?" }));
    expect((await screen.findByRole("status")).textContent).toContain("Enter your email address above first");
    expect(auth.sendPasswordReset).not.toHaveBeenCalled();
    email("ada@example.com");
    fireEvent.click(screen.getByRole("button", { name: "Forgot password?" }));
    await waitFor(() => expect(auth.sendPasswordReset).toHaveBeenCalledWith("ada@example.com"));
    // The same words whether or not the address has an account.
    expect((await screen.findByText(/If ada@example\.com has an account/)).textContent).toContain("link to choose a new password");
  });

  it("asks a new customer for their name: shops and riders see it", async () => {
    fireEvent.click(screen.getByRole("button", { name: "Create an account" }));
    email("ada@example.com");
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "long enough" } });
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Enter your name");
    expect(auth.signUp).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Your name"), { target: { value: " Ada Obi " } });
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() => expect(auth.signUp).toHaveBeenCalledWith("Ada Obi", "ada@example.com", "long enough"));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/"));
  });
});
