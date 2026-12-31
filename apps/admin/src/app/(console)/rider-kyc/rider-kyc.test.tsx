import { ApiError, type RiderKycReview, type RiderKycSummary } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

const summary = (over: Partial<RiderKycSummary>): RiderKycSummary => ({
  uid: "rider-1", full_name: "Musa Bello", whatsapp_phone: "+2348011112222", status: "submitted", submitted_at: "2026-12-25T09:00:00Z",
  id_label: "Driver's licence", missing: 0, ...over,
});
const review = (over: Partial<RiderKycReview>): RiderKycReview => ({
  uid: "rider-1", status: "submitted", editable: false, full_name: "Musa Bello", whatsapp_phone: "+2348011112222", email: "musa@example.com",
  residential_address: "12 Bode Thomas Street, Surulere", id_type: "drivers_licence", id_label: "Driver's licence",
  id_types: [{ key: "national_id", label: "National ID card or NIN slip" }, { key: "drivers_licence", label: "Driver's licence" }],
  documents: { id_card: { label: "Photo of the ID", uploaded: true, content_type: "image/jpeg", uploaded_at: "2026-12-25T08:59:00Z" } },
  missing: [], review_note: null, submitted_at: "2026-12-25T09:00:00Z", reviewed_at: null, reviewed_by: null, updated_at: "2026-12-25T09:00:00Z",
  earlier_documents: [], ...over,
});
let riders: RiderKycSummary[] = [];
let detail = review({});
let asked = "";
let permissions = ["applications:review", "riders:manage"];
const api = {
  me: { get: vi.fn(async () => ({ permissions })) },
  admin: {
    riderKyc: vi.fn(async (_status?: string) => riders),
    riderKycDetail: vi.fn(async (_uid: string) => detail),
    riderKycDocument: vi.fn(async (_uid: string, kind: string) => new Blob([kind])),
    decideRiderKyc: vi.fn(async (_uid: string, _body: object) => detail),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(asked) }));

const { default: RiderKycPage } = await import("./page");
const show = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><RiderKycPage /></QueryClientProvider>);
async function open() {
  show();
  fireEvent.click(await screen.findByRole("button", { name: "Review: Musa Bello" }));
}

beforeAll(() => {
  URL.createObjectURL = vi.fn(() => "blob:id-card");
  URL.revokeObjectURL = vi.fn();
});
beforeEach(() => {
  asked = "";
  permissions = ["applications:review", "riders:manage"];
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("the team checks a rider's ID card", () => {
  it("shows the photo beside the name it must match and what to check, and verifies the rider", async () => {
    riders = [summary({})];
    detail = review({});
    await open();
    expect(screen.getByText(/WhatsApp \+2348011112222 · Driver's licence · submitted/)).toBeTruthy();
    const photo = await screen.findByRole("img", { name: "Photo of the ID" });
    expect(photo.getAttribute("src")).toBe("blob:id-card");
    expect(api.admin.riderKycDocument.mock.calls).toEqual([["rider-1", "id_card"]]);
    expect(screen.getByText("12 Bode Thomas Street, Surulere")).toBeTruthy();
    const checks = within(screen.getByRole("list")).getAllByRole("listitem").map((li) => li.textContent);
    expect(checks).toEqual(["The photo is clear.", "The name on the ID is the name above.", "The ID has not expired."]);
    expect(document.body.textContent).not.toMatch(/guarantor|permanent|sent before/i);

    fireEvent.click(screen.getByRole("button", { name: "Verify rider" }));
    await waitFor(() => expect(api.admin.decideRiderKyc).toHaveBeenCalledWith("rider-1", { approve: true, note: undefined }));
  });

  it("asks for a new photo only with a note that says what is wrong", async () => {
    riders = [summary({})];
    detail = review({});
    await open();
    const ask = await screen.findByRole<HTMLButtonElement>("button", { name: "Ask for a new photo" });
    expect(ask.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Note to the rider"), { target: { value: "   " } });
    expect(ask.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Note to the rider"), { target: { value: " The photo is blurred " } });
    fireEvent.click(ask);
    await waitFor(() => expect(api.admin.decideRiderKyc).toHaveBeenCalledWith("rider-1", { approve: false, note: "The photo is blurred" }));
  });

  it("cannot verify a rider who sent the longer form of before, without an ID card", async () => {
    riders = [summary({ id_label: null, missing: 2 })];
    detail = review({
      id_type: null, id_label: null, missing: ["the kind of ID", "a photo of the ID"],
      documents: { id_card: { label: "Photo of the ID", uploaded: false, content_type: null, uploaded_at: null } },
    });
    await open();
    expect((await screen.findByRole<HTMLButtonElement>("button", { name: "Verify rider" })).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Note to the rider"), { target: { value: "Please send a photo of your ID card" } });
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "Ask for a new photo" }).disabled).toBe(false);
  });

  it("shows the files of a rider verified with the longer form, and asks nothing more of them", async () => {
    riders = [summary({ status: "verified", id_label: null, missing: 2 })];
    detail = review({
      status: "verified", id_type: null, id_label: null, missing: ["the kind of ID", "a photo of the ID"],
      documents: { id_card: { label: "Photo of the ID", uploaded: false, content_type: null, uploaded_at: null } },
      earlier_documents: [
        { kind: "riders_card", label: "Rider's card or licence", content_type: "image/png", uploaded_at: "2026-11-20T09:00:00Z" },
        { kind: "guarantor_1_form", label: "Guarantor 1: signed form", content_type: "application/pdf", uploaded_at: "2026-11-20T09:05:00Z" },
      ],
    });
    await open();
    expect(await screen.findByRole("heading", { name: "Sent before" })).toBeTruthy();
    expect(await screen.findByRole("img", { name: "Rider's card or licence" })).toBeTruthy();
    expect(await screen.findByRole("link", { name: "Open the PDF" })).toBeTruthy();
    expect(api.admin.riderKycDocument.mock.calls).toEqual([["rider-1", "riders_card"], ["rider-1", "guarantor_1_form"]]);
    expect(screen.queryByText(/still to do/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Verify rider" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Ask for a new photo" })).toBeNull();
  });

  it("says how much a rider who has not finished still has to do", async () => {
    riders = [summary({ status: "draft", id_label: null, submitted_at: null, missing: 2 })];
    show();
    fireEvent.change(screen.getByLabelText("Status"), { target: { value: "draft" } });
    await waitFor(() => expect(api.admin.riderKyc).toHaveBeenLastCalledWith("draft"));
    expect((await screen.findAllByText("WhatsApp +2348011112222 · 2 still to do"))[0]).toBeTruthy();
    expect(screen.getByText("Not submitted")).toBeTruthy();
  });

  it("opens at one rider, whom the list does not show, and stays with them after the decision", async () => {
    asked = "rider=rider-1";
    detail = review({});
    show();
    const verify = await screen.findByRole("button", { name: "Verify rider" });
    expect(api.admin.riderKyc).not.toHaveBeenCalled();
    expect(api.admin.riderKycDetail.mock.calls).toEqual([["rider-1"]]);
    expect(screen.getByRole("link", { name: "All riders" }).getAttribute("href")).toBe("/rider-kyc");
    expect((await screen.findByRole("link", { name: "About Musa Bello" })).getAttribute("href")).toBe("/riders/rider-1");

    api.admin.decideRiderKyc.mockRejectedValueOnce(new ApiError(409, "conflict", "This rider is suspended. End the suspension on the Riders page first."));
    fireEvent.click(verify);
    expect(await screen.findByText("This rider is suspended. End the suspension on the Riders page first.")).toBeTruthy();
    api.admin.decideRiderKyc.mockImplementationOnce(async () => (detail = review({ status: "verified" })));
    verify.focus();
    fireEvent.click(verify);
    fireEvent.click(verify);
    expect(await screen.findByText("Verified")).toBeTruthy();
    expect(api.admin.decideRiderKyc).toHaveBeenCalledTimes(2); // the refused one, and one more
    expect(screen.queryByRole("button", { name: "Verify rider" })).toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("heading", { name: "Riders' ID cards" }).closest('[tabindex="-1"]')));
  });

  it("says how it stands when a colleague was faster, and forgets the rider when that is read", async () => {
    riders = [summary({})];
    detail = review({});
    await open();
    fireEvent.change(await screen.findByLabelText("Note to the rider"), { target: { value: "The photo is blurred" } });
    api.admin.decideRiderKyc.mockImplementationOnce(async () => {
      detail = review({ status: "verified" });
      riders = [];
      throw new ApiError(409, "invalid_transition", "Somebody has decided about it already");
    });
    fireEvent.click(screen.getByRole("button", { name: "Ask for a new photo" }));
    expect((await screen.findByRole("status")).textContent).toBe("Somebody has decided about it meanwhile. This is how it stands now:");
    expect(screen.getByText("Verified", { selector: "span" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Verify rider" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Close: Musa Bello" }));
    expect(await screen.findByText("Nothing to review")).toBeTruthy();
  });

  it("says what a rider without a photo waits for, and leads to their page only who may see it", async () => {
    asked = "rider=rider-1";
    permissions = ["applications:review"];
    for (const [status, words] of [
      ["draft", "They have not sent their ID card yet. They do that in the rider app, or on our website."],
      ["needs_changes", "We asked them for a new photo. They have not sent it yet."],
      ["rejected", "We turned their sign-up down. They can sign up again, and then send a photo of their ID card."],
    ] as const) {
      detail = review({ status });
      show();
      expect(await screen.findByText(words)).toBeTruthy();
      expect(screen.queryByRole("button", { name: "Verify rider" })).toBeNull();
      expect(screen.queryByRole("link", { name: /^About/ })).toBeNull();
      cleanup();
    }
  });

  it("can be asked for again, and keeps the note while that fails", async () => {
    asked = "rider=rider-9";
    api.admin.riderKycDetail.mockRejectedValueOnce(new ApiError(404, "not_found", "This rider has not signed up for the ID check"));
    detail = review({});
    show();
    expect(await screen.findByText("This rider has not signed up for the ID check")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    const note = await screen.findByLabelText<HTMLTextAreaElement>("Note to the rider");
    fireEvent.change(note, { target: { value: "The photo is blurred" } });
    api.admin.riderKycDetail.mockRejectedValueOnce(new ApiError(503, "unavailable", "That did not work just now"));
    fireEvent.click(screen.getByRole("button", { name: "Ask for a new photo" }));
    expect(await screen.findByText("That did not work just now")).toBeTruthy(); // decided, but what is so now could not be read
    expect(note.value).toBe("The photo is blurred");
  });
});
