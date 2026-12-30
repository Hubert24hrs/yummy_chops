import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const check = vi.fn(async (_code: string) => "linked");
const auth = {
  signIn: vi.fn(), signUp: vi.fn(async () => undefined), signInWithGoogle: vi.fn(async () => "linked"),
  sendPasswordReset: vi.fn(async (_email: string) => undefined),
  sendPhoneCode: vi.fn(async (_phone: string, _holder: HTMLElement, _stop: AbortSignal, _adding: boolean) => check),
};
const replace = vi.fn();
vi.mock("@/lib/auth", async (orig) => ({ ...(await orig<typeof import("@/lib/auth")>()), useAuth: () => auth }));
vi.mock("@/lib/api", () => ({ useApi: () => ({ me: { addresses: async () => [{ id: "a1" }] } }) }));
const startNear = vi.fn();
vi.mock("@/lib/location", () => ({ useLocation: () => ({ startNear }) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace }), useSearchParams: () => new URLSearchParams(), usePathname: () => "/login" }));

const { default: LoginPage } = await import("./page");

const failed = (code: string) => Object.assign(new Error(`Firebase: Error (auth/${code}).`), { code: `auth/${code}` });
beforeEach(() => {
  vi.clearAllMocks();
  render(<QueryClientProvider client={new QueryClient()}><LoginPage /></QueryClientProvider>);
});
afterEach(() => { cleanup(); vi.useRealTimers(); });
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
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

  it("with Google goes on to the page, once for two presses, and says in words what went wrong", async () => {
    auth.signInWithGoogle.mockRejectedValueOnce(failed("invalid-credential"));
    press("Continue with Google");
    press("Continue with Google");
    expect((await screen.findByRole("alert")).textContent).toBe("We couldn't sign you in. Please try again."); // there is no password
    expect(auth.signInWithGoogle).toHaveBeenCalledTimes(1);
    expect(replace).not.toHaveBeenCalled();
    press("Continue with Google");
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/"));
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

describe("signing in with a phone number", () => {
  const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
  async function askForCode() {
    press("Continue with phone number");
    type("Phone number", "0803 123 4567");
    press("Send code");
    await screen.findByLabelText("6-digit code");
  }

  it("sends a code to a Nigerian number, and signs in with it", async () => {
    press("Continue with phone number");
    expect(screen.queryByLabelText("Password")).toBeNull();
    expect(document.activeElement).toBe(screen.getByLabelText("Phone number"));
    type("Phone number", "12345");
    press("Send code");
    expect(screen.getByRole("alert").textContent).toMatch(/^Enter a Nigerian phone number/);
    expect(auth.sendPhoneCode).not.toHaveBeenCalled();

    type("Phone number", "0803 123 4567");
    press("Send code");
    fireEvent.submit(screen.getByLabelText("Phone number").closest("form")!); // Enter, before the button is drawn as busy
    expect(await screen.findByText("0803 123 4567")).toBeTruthy();
    expect(auth.sendPhoneCode).toHaveBeenCalledTimes(1);
    expect(auth.sendPhoneCode).toHaveBeenCalledWith("+2348031234567", expect.any(HTMLElement), expect.any(AbortSignal), false);
    expect(document.activeElement).toBe(screen.getByLabelText("6-digit code"));

    type("6-digit code", "12 34");
    press("Verify & continue");
    expect(screen.getByRole("alert").textContent).toBe("Enter the 6-digit code from the text message");
    expect(check).not.toHaveBeenCalled();
    type("6-digit code", "123456");
    press("Verify & continue");
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/"));
    expect(check).toHaveBeenCalledWith("123456");
  });

  it("says when the code is wrong, and it can be typed again", async () => {
    check.mockRejectedValueOnce(failed("invalid-verification-code"));
    await askForCode();
    type("6-digit code", "000000");
    press("Verify & continue");
    expect((await screen.findByRole("alert")).textContent).toBe("That code isn't right. Check the text message and try again.");
    expect(replace).not.toHaveBeenCalled();
    type("6-digit code", "123456");
    press("Verify & continue");
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/"));
  });

  it("sends the code again only after 30 seconds, and then the first one is worth nothing; the number can be changed", async () => {
    vi.useFakeTimers({ toFake: ["Date", "setInterval", "clearInterval"] });
    await askForCode();
    const again = () => screen.getByRole("button", { name: /^Send the code again/ }) as HTMLButtonElement;
    expect(again().textContent).toBe("Send the code again in 0:30");
    act(() => { vi.advanceTimersByTime(21_000); });
    expect(again().textContent).toBe("Send the code again in 0:09");
    expect(again().disabled).toBe(true);
    act(() => { vi.advanceTimersByTime(9_000); });
    expect(again().textContent).toBe("Send the code again");
    type("6-digit code", "111111");
    fireEvent.click(again());
    fireEvent.click(again());
    expect(await screen.findByText(/We sent a new code to/)).toBeTruthy();
    expect(auth.sendPhoneCode).toHaveBeenCalledTimes(2);
    expect((screen.getByLabelText("6-digit code") as HTMLInputElement).value).toBe("");
    expect(again().disabled).toBe(true);

    press("Change the number");
    expect((screen.getByLabelText("Phone number") as HTMLInputElement).value).toBe("0803 123 4567");
  });

  it("can be given up while Google asks for pictures, and leaving the page gives it up too", async () => {
    auth.sendPhoneCode.mockImplementation((_phone, _holder, stop) => new Promise((_, no) => stop.addEventListener("abort", () => no(stop.reason))));
    press("Continue with phone number");
    type("Phone number", "08031234567");
    press("Send code");
    expect(await screen.findByRole("button", { name: "Sending…" })).toBeTruthy();
    press("Cancel");
    expect(await screen.findByRole("button", { name: "Send code" })).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull(); // they did that themselves

    press("Send code");
    await waitFor(() => expect(auth.sendPhoneCode).toHaveBeenCalledTimes(2));
    press("Continue with email");
    expect(auth.sendPhoneCode.mock.calls[1]![2].aborted).toBe(true);
    expect(screen.getByLabelText("Password")).toBeTruthy();
    auth.sendPhoneCode.mockImplementation(async () => check);
  });

  it("says in words why no code was sent", async () => {
    auth.sendPhoneCode.mockRejectedValueOnce(failed("quota-exceeded"));
    press("Continue with phone number");
    type("Phone number", "08031234567");
    press("Send code");
    expect((await screen.findByRole("alert")).textContent).toBe("We can't send more text messages right now. Try again later, or sign in another way.");
  });
});
