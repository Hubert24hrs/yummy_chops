import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const ADDED = "Added. You can sign in with it from now on.";
const ada = { uid: "ada", email: null as string | null, phoneNumber: null as string | null, providerData: [] as { providerId: string }[] };
const check = vi.fn(async (_code: string) => "linked");
const auth = {
  user: ada, isGuest: false,
  addGoogle: vi.fn(async (): Promise<void> => undefined), addEmail: vi.fn(async (_email: string, _password: string): Promise<void> => undefined),
  sendPhoneCode: vi.fn(async (_phone: string, _holder: HTMLElement, _stop: AbortSignal, _adding: boolean) => check),
};
vi.mock("@/lib/auth", async (orig) => ({ ...(await orig<typeof import("@/lib/auth")>()), useAuth: () => auth }));

const { WaysToSignIn } = await import("./ways-to-sign-in");

const failed = (code: string) => Object.assign(new Error(`Firebase: Error (auth/${code}).`), { code: `auth/${code}` });
const card = () => <QueryClientProvider client={new QueryClient()}><WaysToSignIn /></QueryClientProvider>;
/** The account as Firebase gives it: with these ways to sign in to it. */
function be(ways: string[], over: Partial<typeof ada> = {}) {
  auth.user = { ...ada, ...over, providerData: ways.map((providerId) => ({ providerId })) };
}
const row = (name: string) => within(screen.getByText(name).closest("li")!);
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

beforeEach(() => {
  vi.clearAllMocks();
  auth.isGuest = false;
});
afterEach(cleanup);

describe("how somebody can sign in to their account", () => {
  it("says what they have, and what they can add", () => {
    be(["password", "phone", "apple.com"], { email: "ada@example.com", phoneNumber: "+2348031234567" });
    render(card());
    expect(row("Email and password").getByText("ada@example.com")).toBeTruthy();
    expect(row("Phone number").getByText("0803 123 4567")).toBeTruthy();
    expect(row("Apple").getByText("Connected")).toBeTruthy();
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["Connect Google"]);
  });

  it("is not there for a guest", () => {
    auth.isGuest = true;
    be([]);
    expect(render(card()).container.textContent).toBe("");
  });

  it("adds a phone number with the code from the text message", async () => {
    be(["google.com"], { email: "ada@example.com" });
    render(card());
    expect(row("Google").getByText("Connected")).toBeTruthy();
    expect(screen.queryByText("Apple")).toBeNull();
    press("Add your phone number");
    expect(screen.queryByText(/You don't need a password/)).toBeNull(); // that is for signing in
    type("Phone number", "0803 123 4567");
    press("Send code");
    await screen.findByLabelText("6-digit code");
    expect(auth.sendPhoneCode).toHaveBeenCalledWith("+2348031234567", expect.any(HTMLElement), expect.any(AbortSignal), true);

    check.mockRejectedValueOnce(failed("credential-already-in-use"));
    type("6-digit code", "123456");
    press("Verify & continue");
    expect((await screen.findByRole("alert")).textContent).toBe("This phone number already belongs to another Yummy Chops account. Use another number.");

    check.mockImplementationOnce(async () => {
      be(["google.com", "phone"], { email: "ada@example.com", phoneNumber: "+2348031234567" });
      return "linked";
    });
    press("Verify & continue");
    expect(await screen.findByText(ADDED)).toBeTruthy();
    expect(screen.queryByLabelText("6-digit code")).toBeNull();
    expect(row("Phone number").getByText("0803 123 4567")).toBeTruthy();
  });

  it("adds an email address with a password", async () => {
    be(["phone"], { phoneNumber: "+2348031234567" });
    render(card());
    press("Add an email address");
    type("Email", "ada");
    type("Password", "short");
    press("Add it");
    expect((await screen.findAllByRole("alert")).map((a) => a.textContent)).toEqual(["Enter a valid email", "At least 6 characters"]);
    expect(auth.addEmail).not.toHaveBeenCalled();

    auth.addEmail.mockRejectedValueOnce(failed("email-already-in-use"));
    type("Email", "ada@example.com");
    type("Password", "long enough");
    press("Add it");
    expect(await screen.findByText("This email address already belongs to another Yummy Chops account. Use another one.")).toBeTruthy();
    expect(auth.addEmail).toHaveBeenCalledWith("ada@example.com", "long enough");

    auth.addEmail.mockImplementationOnce(async () => be(["phone", "password"], { email: "ada@example.com", phoneNumber: "+2348031234567" }));
    press("Add it");
    expect(await screen.findByText(ADDED)).toBeTruthy();
    expect(row("Email and password").getByText("ada@example.com")).toBeTruthy();
    expect(screen.queryByLabelText("Password")).toBeNull();
  });

  it("connects Google, once for two presses, and says why it did not work", async () => {
    be(["password"], { email: "ada@example.com" });
    render(card());
    auth.addGoogle.mockRejectedValueOnce(failed("credential-already-in-use"));
    press("Connect Google");
    press("Connect Google");
    expect((await screen.findByRole("alert")).textContent).toBe("This Google account already belongs to another Yummy Chops account. Choose another one.");
    expect(auth.addGoogle).toHaveBeenCalledTimes(1);

    auth.addGoogle.mockImplementationOnce(async () => be(["password", "google.com"], { email: "ada@example.com" }));
    press("Connect Google");
    expect(await screen.findByText(ADDED)).toBeTruthy();
    expect(row("Google").getByText("Connected")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("closes the fields of one way when another one is opened", () => {
    be([]);
    render(card());
    press("Add an email address");
    press("Add your phone number");
    expect(screen.queryByLabelText("Password")).toBeNull();
    expect(screen.getByLabelText("Phone number")).toBeTruthy();
    press("Close");
    expect(screen.queryByLabelText("Phone number")).toBeNull();
  });
});
