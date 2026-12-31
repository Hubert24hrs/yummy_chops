import { ApiError, type RiderKyc } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const PHOTO = { label: "Photo of the ID", uploaded: true, content_type: "image/jpeg", uploaded_at: "2026-12-25T10:00:00Z" };
function kycOf(over: Partial<RiderKyc> = {}): RiderKyc {
  return {
    uid: "u1", status: "draft", editable: true, full_name: "Bayo Rider", whatsapp_phone: "+2348033333333", email: "bayo@gmail.com",
    residential_address: "12 Admiralty Way, Lekki", id_type: null,
    id_types: [
      { key: "national_id", label: "National ID card or NIN slip" }, { key: "drivers_licence", label: "Driver's licence" },
      { key: "voters_card", label: "Voter's card" }, { key: "passport", label: "International passport" },
    ],
    documents: { id_card: { label: "Photo of the ID", uploaded: false, content_type: null, uploaded_at: null } },
    missing: ["the kind of ID", "a photo of the ID"], review_note: null, submitted_at: null, reviewed_at: null, reviewed_by: null, updated_at: null,
    ...over,
  };
}

const api = {
  riderKyc: {
    get: vi.fn(async () => kycOf()),
    update: vi.fn(async (d: { id_type: RiderKyc["id_type"] }) => kycOf({ ...d, missing: ["a photo of the ID"] })),
    upload: vi.fn(async (_data: string) => kycOf({ id_type: "voters_card", documents: { id_card: PHOTO }, missing: [] })),
    submit: vi.fn(async () => kycOf({ status: "submitted", editable: false, id_type: "voters_card", documents: { id_card: PHOTO }, missing: [] })),
  },
};
const auth = { user: { uid: "u1" }, loading: false, refreshToken: vi.fn(async () => undefined), signIn: vi.fn(), signUp: vi.fn(), signInWithGoogle: vi.fn() };
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("@/lib/auth", () => ({ useAuth: () => auth, authErrorMessage: (e: Error) => e.message }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace: vi.fn(), push: vi.fn() }), useSearchParams: () => new URLSearchParams(), usePathname: () => "/ride/kyc" }));

const { default: RiderKycPage } = await import("./page");

function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={qc}><RiderKycPage /></QueryClientProvider>);
}
const submitButton = () => screen.getByRole<HTMLButtonElement>("button", { name: "Submit for checking" });
const jpeg = () => new File([new Uint8Array([0xff, 0xd8, 0xff, 0xe0])], "id.jpg", { type: "image/jpeg" });

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  api.riderKyc.get.mockImplementation(async () => kycOf());
});

describe("A rider's KYC on the website: one valid ID card (ADR-0039)", () => {
  it("asks for the kind of ID and one photo of it, then submits", async () => {
    show();
    // The first page that is drawn here takes longer on a busy computer.
    expect(await screen.findByRole("heading", { name: "Complete your KYC" }, { timeout: 10_000 })).toBeTruthy();
    expect(screen.getByText("2 things still to do: the kind of ID, a photo of the ID.")).toBeTruthy();
    expect(screen.getByText("Bayo Rider")).toBeTruthy(); // the name the ID must have
    expect(screen.getAllByRole("radio").map((r) => r.textContent)).toEqual([
      "National ID card or NIN slip", "Driver's licence", "Voter's card", "International passport",
    ]);
    expect(screen.queryByRole("textbox")).toBeNull(); // nothing to type in
    expect(submitButton().disabled).toBe(true);

    fireEvent.click(screen.getByRole("radio", { name: "Voter's card" }));
    await waitFor(() => expect(api.riderKyc.update).toHaveBeenCalledWith({ id_type: "voters_card" }));
    expect(await screen.findByText("1 thing still to do: a photo of the ID.")).toBeTruthy();
    expect(screen.getByRole("radio", { name: "Voter's card" }).getAttribute("aria-checked")).toBe("true");
    expect(submitButton().disabled).toBe(true);

    fireEvent.change(screen.getByLabelText("A photo of your ID"), { target: { files: [jpeg()] } });
    await waitFor(() => expect(api.riderKyc.upload).toHaveBeenCalledTimes(1));
    expect(api.riderKyc.upload.mock.calls[0]![0]).toMatch(/^data:image\/jpeg;base64,/);
    expect(await screen.findByText("All done: submit it for checking.")).toBeTruthy();

    fireEvent.click(submitButton());
    expect(await screen.findByRole("heading", { name: "With the team for review" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Contact support" }).getAttribute("href")).toBe("/support/new"); // while they wait too
    expect(api.riderKyc.submit).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("radio")).toBeNull(); // no changes while the team checks it
    expect(screen.queryByRole("button", { name: "Submit for checking" })).toBeNull();
  });

  it("says why a choice or a photo was refused, and keeps what was saved before", async () => {
    api.riderKyc.get.mockImplementation(async () => kycOf({ id_type: "passport", missing: ["a photo of the ID"] }));
    api.riderKyc.update.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops. Check your connection and try again."));
    show();
    fireEvent.click(await screen.findByRole("radio", { name: "Voter's card" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/We couldn't reach Yummy Chops/);
    expect(screen.getByRole("radio", { name: "International passport" }).getAttribute("aria-checked")).toBe("true");

    api.riderKyc.upload.mockRejectedValueOnce(new ApiError(422, "validation_failed", "Send a photo (JPEG, PNG or WebP)"));
    fireEvent.change(screen.getByLabelText("A photo of your ID"), { target: { files: [jpeg()] } });
    await waitFor(() => expect(screen.getByRole("alert").textContent).toBe("Send a photo (JPEG, PNG or WebP)"));
    expect(submitButton().disabled).toBe(true);
  });

  it("a photo that is too large is refused before it is read or sent", async () => {
    show();
    await screen.findByRole("heading", { name: "Complete your KYC" });
    const read = vi.spyOn(FileReader.prototype, "readAsDataURL");
    const large = new File([new Uint8Array(5 * 1024 * 1024 + 1)], "id.jpg", { type: "image/jpeg" });
    fireEvent.change(screen.getByLabelText("A photo of your ID"), { target: { files: [large] } });
    expect(await screen.findByText("This photo is too large (at most 5 MB). Choose a smaller one.")).toBeTruthy();
    expect(read).not.toHaveBeenCalled();
    expect(api.riderKyc.upload).not.toHaveBeenCalled();
    read.mockRestore();
  });

  it("a rider who signed up a moment ago gets a fresh sign-in token, then their KYC", async () => {
    api.riderKyc.get.mockRejectedValueOnce(new ApiError(403, "forbidden", "Riders only"));
    show();
    expect(await screen.findByRole("heading", { name: "Complete your KYC" })).toBeTruthy();
    expect(auth.refreshToken).toHaveBeenCalledTimes(1);
  });

  it("without a connection it can be tried again", async () => {
    api.riderKyc.get.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops. Check your connection and try again."));
    show();
    expect((await screen.findByRole("alert")).textContent).toMatch(/We couldn't reach Yummy Chops/);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { name: "Complete your KYC" })).toBeTruthy();
  });

  it("an account that is not a rider is sent to sign up", async () => {
    api.riderKyc.get.mockRejectedValue(new ApiError(403, "forbidden", "Riders only"));
    show();
    expect(await screen.findByText("This account is not a rider yet.")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Sign up as a rider first" }).getAttribute("href")).toBe("/ride");
  });

  it("shows the team's note when changes are asked, and takes a new photo", async () => {
    const asked = { status: "needs_changes" as const, review_note: "The photo is blurred", id_type: "passport" as const, documents: { id_card: PHOTO }, missing: [] };
    api.riderKyc.get.mockImplementation(async () => kycOf(asked));
    api.riderKyc.upload.mockImplementationOnce(async () => kycOf(asked));
    show();
    expect(await screen.findByRole("heading", { name: "Please fix your KYC" })).toBeTruthy();
    expect(screen.getByText("The photo is blurred")).toBeTruthy();
    expect(screen.getByText("Replace the photo")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("A photo of your ID"), { target: { files: [jpeg()] } });
    expect((await screen.findByRole("status")).textContent).toBe("Photo uploaded.");
    fireEvent.click(submitButton());
    await waitFor(() => expect(api.riderKyc.submit).toHaveBeenCalledTimes(1));
  });

  it("a rider sent back with the longer form of before is asked only for the ID card", async () => {
    api.riderKyc.get.mockImplementation(async () => kycOf({ status: "needs_changes", review_note: "The permit has expired" }));
    show();
    expect(await screen.findByText("The permit has expired")).toBeTruthy();
    expect(screen.getByText("2 things still to do: the kind of ID, a photo of the ID.")).toBeTruthy();
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(submitButton().disabled).toBe(true);
  });

  it("a verified rider has nothing more to send", async () => {
    // Verified with the longer form of before: no kind of ID and no photo of one, and none is asked for.
    api.riderKyc.get.mockImplementation(async () => kycOf({ status: "verified", editable: false }));
    show();
    expect(await screen.findByRole("heading", { name: "Verified" })).toBeTruthy();
    expect(screen.queryByText(/still to do/)).toBeNull();
    expect(screen.queryByLabelText("A photo of your ID")).toBeNull();
  });

  it("a suspended rider reads that first, not that they are verified and can go online", async () => {
    api.riderKyc.get.mockImplementation(async () => kycOf({ status: "verified", editable: false, suspended: true }));
    show();
    const suspended = await screen.findByRole("heading", { name: "Your rider account is suspended" });
    expect(suspended.parentElement!.textContent).toBe("Your rider account is suspended" + "You can't take deliveries for now." + "Contact support");
    expect(screen.getByRole("link", { name: "Contact support" }).getAttribute("href")).toBe("/support/new"); // only there
    expect(screen.queryByText(/Verified|go online/)).toBeNull();
    cleanup();

    // With an ID card that was not accepted yet they read both, the suspension above.
    api.riderKyc.get.mockImplementation(async () => kycOf({ status: "needs_changes", review_note: "The photo is blurred", suspended: true }));
    show();
    await screen.findByText("The photo is blurred");
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual(["Your rider account is suspended", "Please fix your KYC", "Your ID card"]);
    // They can still send it, and go on reading what comes first.
    api.riderKyc.update.mockImplementationOnce(async (d) => kycOf({ ...d, missing: ["a photo of the ID"], suspended: true }));
    fireEvent.click(screen.getByRole("radio", { name: "Voter's card" }));
    await screen.findByText("1 thing still to do: a photo of the ID.");
    expect(screen.getByRole("heading", { name: "Your rider account is suspended" })).toBeTruthy();
  });
});
