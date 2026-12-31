import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { ApiError } from "@gudmeal/api-client";
import { afterEach, describe, expect, it, vi } from "vitest";

const api = {
  applications: {
    rider: vi.fn(async (body: object) => ({ id: "app-1", ...body })),
    mine: vi.fn(async (): Promise<object[]> => []),
  },
};
const auth = {
  user: { uid: "u1", email: "bayo@gmail.com", displayName: "Bayo Rider" },
  loading: false,
  signIn: vi.fn(),
  signUp: vi.fn(),
  signInWithGoogle: vi.fn(),
  refreshToken: vi.fn(async () => undefined),
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("@/lib/auth", () => ({ useAuth: () => auth, authErrorMessage: (e: Error) => e.message }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
  usePathname: () => "/ride",
}));

const { default: RidePage } = await import("./page");

function show(page: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{page}</QueryClientProvider>);
}

function fillIn(address: string) {
  fireEvent.change(screen.getByLabelText("WhatsApp phone number"), { target: { value: "+2348033333333" } });
  fireEvent.change(screen.getByLabelText("Residential address"), { target: { value: address } });
}
const signUp = () => fireEvent.click(screen.getByRole("button", { name: "Sign up as a rider" }));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("Become our rider", () => {
  it("says that one valid ID card is all a rider sends", () => {
    show(<RidePage />);
    expect(screen.getByText(/a photo of one valid ID card\. That can be your National ID card or NIN slip, driver's licence, voter's card or international passport\./)).toBeTruthy();
    expect(screen.getByRole("link", { name: "here on the website" }).getAttribute("href")).toBe("/ride/kyc");
    expect(document.body.textContent).not.toMatch(/guarantor|permanent address|plate number|selfie/i);
  });

  it("asks for the sign-up details, sends them, then points to the KYC", async () => {
    show(<RidePage />);
    expect(screen.getByRole("heading", { name: "Become our rider" })).toBeTruthy();
    expect((screen.getByLabelText("Full name") as HTMLInputElement).value).toBe("Bayo Rider"); // from the account
    expect((screen.getByLabelText("Email") as HTMLInputElement).value).toBe("bayo@gmail.com");
    fillIn("12 Admiralty Way, Lekki");
    signUp();
    await waitFor(() =>
      expect(api.applications.rider).toHaveBeenCalledWith({
        full_name: "Bayo Rider",
        phone: "+2348033333333",
        email: "bayo@gmail.com",
        residential_address: "12 Admiralty Way, Lekki",
        vehicle: "motorcycle",
        city: "Lagos",
      }),
    );
    expect(await screen.findByRole("heading", { name: "You're signed up" })).toBeTruthy();
    expect(auth.refreshToken).toHaveBeenCalled(); // the KYC needs a token that says "rider"
    expect(screen.getByRole("link", { name: "Complete your KYC" }).getAttribute("href")).toBe("/ride/kyc");
  });

  it("sends the city they will ride in, and carries on when an earlier try had got through", async () => {
    api.applications.rider.mockRejectedValueOnce(new ApiError(409, "conflict", "You already have an application under review"));
    api.applications.mine.mockResolvedValueOnce([{ type: "restaurant", status: "rejected" }, { type: "rider", status: "submitted" }]);
    show(<RidePage />);
    fillIn("4 Ogui Road, Enugu");
    fireEvent.change(screen.getByLabelText("City you will ride in"), { target: { value: "Enugu" } });
    signUp();
    await waitFor(() => expect(api.applications.rider).toHaveBeenCalledWith(expect.objectContaining({ city: "Enugu" })));
    expect(await screen.findByRole("heading", { name: "You're signed up" })).toBeTruthy();
  });

  it.each([
    ["Your rider account is suspended. Please contact our support team", [{ type: "rider", status: "approved" }]],
    ["You are a rider already. Sign in to Yummy Chops Rider with this account", []],
  ])("says why somebody cannot sign up, with a way to our team: %s", async (words, earlier) => {
    api.applications.rider.mockRejectedValueOnce(new ApiError(409, "conflict", words));
    api.applications.mine.mockResolvedValueOnce(earlier);
    show(<RidePage />);
    fillIn("12 Admiralty Way, Lekki");
    signUp();
    expect((await screen.findByRole("alert")).textContent).toBe(words);
    expect(screen.getByRole("link", { name: "Contact support" }).getAttribute("href")).toBe("/support/new");
    expect(screen.queryByText("You're signed up")).toBeNull();
    expect(auth.refreshToken).not.toHaveBeenCalled();
  });

  it("without a connection it says so, and another try goes through", async () => {
    api.applications.rider.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops. Check your connection and try again."));
    show(<RidePage />);
    fillIn("12 Admiralty Way, Lekki");
    signUp();
    expect((await screen.findByRole("alert")).textContent).toMatch(/^We couldn't reach Yummy Chops/);
    expect(screen.queryByRole("link", { name: "Contact support" })).toBeNull();
    signUp();
    expect(await screen.findByRole("heading", { name: "You're signed up" })).toBeTruthy();
  });

  it("does not sign up without a WhatsApp number and an address", async () => {
    show(<RidePage />);
    signUp();
    expect(await screen.findByText("Enter your WhatsApp number")).toBeTruthy();
    expect(screen.getByText("Enter where you live")).toBeTruthy();
    expect(api.applications.rider).not.toHaveBeenCalled();
  });
});
