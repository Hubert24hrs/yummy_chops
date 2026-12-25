import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const auth = { signIn: vi.fn(), sendPasswordReset: vi.fn(async (_email: string) => undefined) };
vi.mock("@/lib/auth", () => ({ authErrorMessage: () => "no", useAuth: () => auth }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace: vi.fn() }) }));

const { default: LoginPage } = await import("./page");
afterEach(cleanup);

describe("signing in", () => {
  it("emails a link to someone who forgot their password", async () => {
    render(<LoginPage />);
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: " owner@example.com " } });
    fireEvent.click(screen.getByRole("button", { name: "Forgot password?" }));
    await waitFor(() => expect(auth.sendPasswordReset).toHaveBeenCalledWith("owner@example.com"));
    expect((await screen.findByRole("status")).textContent).toContain("If owner@example.com has an account");
    expect(auth.signIn).not.toHaveBeenCalled();
  });
});
