import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { ApiError } from "@gudmeal/api-client";
import { afterEach, describe, expect, it, vi } from "vitest";

const api = { applications: { rider: vi.fn(async (body: object) => ({ id: "app-1", ...body })) } };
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

afterEach(() => {
  cleanup();
  api.applications.rider.mockClear();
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
    fireEvent.change(screen.getByLabelText("WhatsApp phone number"), { target: { value: "+2348033333333" } });
    fireEvent.change(screen.getByLabelText("Residential address"), { target: { value: "12 Admiralty Way, Lekki" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign up as a rider" }));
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
    show(<RidePage />);
    fireEvent.change(screen.getByLabelText("WhatsApp phone number"), { target: { value: "+2348033333333" } });
    fireEvent.change(screen.getByLabelText("Residential address"), { target: { value: "4 Ogui Road, Enugu" } });
    fireEvent.change(screen.getByLabelText("City you will ride in"), { target: { value: "Enugu" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign up as a rider" }));
    await waitFor(() => expect(api.applications.rider).toHaveBeenCalledWith(expect.objectContaining({ city: "Enugu" })));
    expect(await screen.findByRole("heading", { name: "You're signed up" })).toBeTruthy();
  });

  it("does not sign up without a WhatsApp number and an address", async () => {
    show(<RidePage />);
    fireEvent.click(screen.getByRole("button", { name: "Sign up as a rider" }));
    expect(await screen.findByText("Enter your WhatsApp number")).toBeTruthy();
    expect(screen.getByText("Enter where you live")).toBeTruthy();
    expect(api.applications.rider).not.toHaveBeenCalled();
  });
});
