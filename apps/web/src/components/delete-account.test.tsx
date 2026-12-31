import { ApiError } from "@gudmeal/api-client";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/** Deleting an account (ADR-0035): nothing goes before the API has agreed, and the page says it is done. */
const calls: string[] = [];
const replace = vi.fn();
const api = { me: { checkAccountDeletion: vi.fn(async () => { calls.push("check"); }), deleteAccount: vi.fn(async () => { calls.push("account"); return { deleted: true }; }) } };
const agents = { deleteAllThreads: vi.fn(async () => { calls.push("chats"); }) };
const signOut = vi.fn(async () => { calls.push("sign out"); });
vi.mock("@/lib/api", () => ({ useApi: () => api, useAgentsApi: () => agents }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ signOut }) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace }) }));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: ReactNode }) => <a href={href}>{children}</a> }));

const { DeleteAccount } = await import("./delete-account");

beforeEach(() => { calls.length = 0; vi.clearAllMocks(); });
afterEach(cleanup);

function confirm() {
  render(<DeleteAccount />);
  fireEvent.click(screen.getByRole("button", { name: "Delete my account" }));
  fireEvent.click(screen.getByRole("button", { name: "Yes, delete my account" }));
}

describe("deleting an account", () => {
  it("says first what stays, and can be called off", () => {
    render(<DeleteAccount />);
    fireEvent.click(screen.getByRole("button", { name: "Delete my account" }));
    expect(screen.getByText(/We keep the record of past orders and payments/)).toBeTruthy();
    expect(screen.getByText(/We erase .* and what you wrote to our team with your photos\.$/)).toBeTruthy();
    expect(screen.getByText(/^Orders, group orders and refunds that are not finished yet must be finished first\./)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Keep my account" }));
    expect(screen.getByRole("button", { name: "Delete my account" })).toBeTruthy();
    expect(calls).toEqual([]);
  });

  it("keeps the chats with Yummy when the account cannot be deleted yet, and says why", async () => {
    api.me.checkAccountDeletion.mockRejectedValueOnce(new ApiError(409, "conflict", "You have an order that is not finished yet (order K7Q2M9)."));
    confirm();
    expect((await screen.findByRole("alert")).textContent).toBe("You have an order that is not finished yet (order K7Q2M9).");
    expect(screen.getByRole("link", { name: "My orders" }).getAttribute("href")).toBe("/orders");
    expect(screen.getByRole("link", { name: "Write to us" }).getAttribute("href")).toBe("/support/new");
    expect(calls).toEqual([]);
    expect(agents.deleteAllThreads).not.toHaveBeenCalled();
    expect(signOut).not.toHaveBeenCalled();
  });

  it("deletes the chats, then the account, signs out, and goes to a page that says so", async () => {
    confirm();
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/delete-account?deleted=1"));
    expect(calls).toEqual(["check", "chats", "account", "sign out"]);
  });

  it("without a connection it says so and can be pressed again", async () => {
    api.me.checkAccountDeletion.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops. Check your connection and try again."));
    confirm();
    expect((await screen.findByRole("alert")).textContent).toMatch(/^We couldn't reach Yummy Chops/);
    expect(screen.queryByRole("link", { name: "Write to us" })).toBeNull(); // nothing is in the way
    fireEvent.click(screen.getByRole("button", { name: "Yes, delete my account" }));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/delete-account?deleted=1"));
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("still works with an API from before the check", async () => {
    api.me.checkAccountDeletion.mockRejectedValueOnce(new ApiError(404, "not_found", "Not Found"));
    confirm();
    await waitFor(() => expect(calls).toEqual(["chats", "account", "sign out"]));
  });
});
