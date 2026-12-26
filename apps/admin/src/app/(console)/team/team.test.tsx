import { ApiError, type StaffRole, type TeamMember } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

/** `GET /v1/admin/team` as in the sample `p3-admin-team`. What somebody is besides (a customer, a rider) is among the roles too. */
const member = (over: Partial<Omit<TeamMember, "roles">> & { roles?: string[] } = {}) => ({
  uid: "s1", name: "Chidi Eze", email: "chidi@example.com", email_verified: true, phone: null, disabled: false, roles: ["customer", "support_agent"], restaurant_roles: {},
  seen_at: "2026-12-20T13:20:00Z", ...over,
}) as TeamMember;
const BOLA = member({ uid: "me1", name: "Bola Ade", email: "bola@example.com", roles: ["super_admin"], seen_at: null });
let people: TeamMember[];
let permissions: string[];
const team = vi.fn(async () => people);
const findTeamMember = vi.fn(async (_email: string) => member({ uid: "new", name: null, email: "tolu@example.com", roles: ["customer", "rider"], seen_at: undefined }));
const setTeamRoles = vi.fn(async (uid: string, roles: StaffRole[]) => {
  const before = people.find((p) => p.uid === uid) ?? member({ uid, name: null, email: "tolu@example.com", roles: [] });
  const { seen_at: _gone, ...after } = { ...before, roles: ["customer", ...roles] as StaffRole[] };
  people = [...people.filter((p) => p.uid !== uid), ...(roles.length ? [{ ...after, seen_at: before.seen_at }] : [])];
  return after;
});
const me = vi.fn(async () => ({ uid: "me1", permissions }));
vi.mock("@/lib/api", () => ({ useApi: () => ({ me: { get: me }, admin: { team, findTeamMember, setTeamRoles } }) }));

const { default: TeamPage } = await import("./page");
async function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><TeamPage /></QueryClientProvider>);
  await waitFor(() => expect(qc.getQueryData(["me"])).toBeTruthy()); // who is signed in
  await act(async () => { await new Promise((done) => setTimeout(done)); }); // the page knows it too
  return qc;
}
const button = (name: string) => screen.getByRole<HTMLButtonElement>("button", { name });
const role = (name: RegExp) => screen.getByRole<HTMLInputElement>("checkbox", { name });
const find = (email: string) => { fireEvent.change(screen.getByLabelText("Their email address"), { target: { value: email } }); fireEvent.click(button("Find their account")); };
const list = () => within(screen.getByRole("region", { name: "On our team" })).getAllByRole("listitem").map((li) => li.textContent);

beforeEach(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
  people = [BOLA, member()];
  permissions = ["users:manage_roles"];
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("the team", () => {
  it("lists everybody with their roles in words, when they were here, and what is wrong with an account", async () => {
    people = [BOLA, member(), member({ uid: "s2", name: null, email: "tolu@example.com", email_verified: false, disabled: true, roles: ["finance_manager", "hub_agent", "rider"] })];
    await show();
    expect(await screen.findByText("Chidi Eze")).toBeTruthy();
    expect(list()).toEqual([
      "Bola AdeYoubola@example.comAdministratorNot here yetChange roles",
      "Chidi Ezechidi@example.comCustomer careLast here: 20 Dec, 2:20 PMChange roles",
      "tolu@example.comAccount switched offAddress not confirmedFinance, HubNot here yetChange roles".replace("Not here yet", "Last here: 20 Dec, 2:20 PM"),
    ]);
  });

  it("explains every role, and saves what was changed once", async () => {
    const qc = await show();
    const again = vi.spyOn(qc, "invalidateQueries");
    await screen.findByText("Chidi Eze");
    fireEvent.click(button("Change roles of Chidi Eze"));
    const dialog = screen.getByRole("dialog", { name: "What may Chidi Eze do?" });
    expect(within(dialog).getAllByRole("checkbox")).toHaveLength(6);
    expect(role(/^Finance Decides about refunds, payments and payouts/)).toBeTruthy();
    expect([role(/^Customer care/).checked, role(/^Operations/).checked]).toEqual([true, false]);
    expect(button("Save the roles").disabled).toBe(true); // nothing is changed
    fireEvent.click(role(/^Operations/));
    expect(dialog.textContent).toContain("the new role counts within an hour, or as soon as they sign in again");
    const save = button("Save the roles");
    fireEvent.click(save);
    fireEvent.click(save);
    expect((await screen.findByText("Chidi Eze is on our team now: Customer care, Operations.")).getAttribute("role")).toBe("status");
    expect(setTeamRoles.mock.calls).toEqual([["s1", ["support_agent", "operations_manager"]]]); // not that they are a customer
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(list()[1]).toBe("Chidi Ezechidi@example.comCustomer care, OperationsLast here: 20 Dec, 2:20 PMChange roles");
    expect(again.mock.calls.map(([about]) => about!.queryKey)).toEqual([["support-people"], ["team"]]);
  });

  it("takes somebody off with their last role, and says what that does", async () => {
    await show();
    await screen.findByText("Chidi Eze");
    fireEvent.click(button("Change roles of Chidi Eze"));
    fireEvent.click(role(/^Customer care/));
    expect(screen.getByText("Without a role they are off our team, and off this list.")).toBeTruthy();
    expect(screen.getByText("They are signed out everywhere, and have to sign in again.")).toBeTruthy();
    fireEvent.click(button("Save the roles"));
    expect(await screen.findByText("Chidi Eze is no longer on our team.")).toBeTruthy();
    expect(setTeamRoles.mock.calls).toEqual([["s1", []]]);
    expect(list()).toHaveLength(1);
  });

  it("asks a second question before somebody becomes an administrator", async () => {
    await show();
    await screen.findByText("Chidi Eze");
    fireEvent.click(button("Change roles of Chidi Eze"));
    fireEvent.click(role(/^Administrator/));
    expect(within(screen.getByRole("alert")).getByText("Make Chidi Eze an administrator?")).toBeTruthy();
    expect(button("Save the roles").disabled).toBe(true);
    fireEvent.click(role(/^Yes, they may do everything/));
    expect(button("Save the roles").disabled).toBe(false);
    fireEvent.click(role(/^Finance/)); // something else changed: the yes was for what was there before
    expect(button("Save the roles").disabled).toBe(true);
    fireEvent.click(role(/^Yes, they may do everything/));
    fireEvent.click(button("Save the roles"));
    await screen.findByText("Chidi Eze is on our team now: Customer care, Finance, Administrator.");
    expect(setTeamRoles.mock.calls).toEqual([["s1", ["support_agent", "finance_manager", "super_admin"]]]);
  });

  it("asks it too before that role is taken away; the server keeps the last word about oneself", async () => {
    await show();
    await screen.findByText("Bola Ade");
    fireEvent.click(button("Change roles of Bola Ade"));
    fireEvent.click(role(/^Administrator/));
    expect(screen.getByText("Take the administrator role away from Bola Ade?")).toBeTruthy();
    fireEvent.click(role(/^Administrator/)); // back as it was: no question, and nothing to save
    expect(screen.queryByRole("alert")).toBeNull();
    expect(button("Save the roles").disabled).toBe(true);
    fireEvent.click(role(/^Administrator/));
    fireEvent.click(role(/^Yes, take it away/));
    const no = "You can't stop being an administrator yourself. Another administrator can do that for you";
    setTeamRoles.mockRejectedValueOnce(new ApiError(422, "validation_failed", no));
    fireEvent.click(button("Save the roles"));
    expect(await screen.findByText(no)).toBeTruthy();
    fireEvent.click(button("Cancel"));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(list()[0]).toContain("Administrator");
  });

  it("finds somebody by their address, who gets a role there and then", async () => {
    const [address, steps] = [window.location.href, window.history.length];
    await show();
    await screen.findByText("Chidi Eze");
    expect(button("Find their account").disabled).toBe(true);
    find("  tolu@example.com ");
    expect(await screen.findByRole("dialog", { name: "What may tolu@example.com do?" })).toBeTruthy();
    expect(findTeamMember.mock.calls).toEqual([["tolu@example.com"]]);
    expect(screen.getAllByRole<HTMLInputElement>("checkbox").some((box) => box.checked)).toBe(false); // a rider, but not on our team
    fireEvent.click(role(/^Hub/));
    setTeamRoles.mockRejectedValueOnce(new ApiError(422, "validation_failed", "This address is not confirmed yet: somebody else may have typed it."));
    fireEvent.click(button("Save the roles"));
    expect(await screen.findByText("This address is not confirmed yet: somebody else may have typed it.")).toBeTruthy();
    fireEvent.click(button("Save the roles"));
    expect(await screen.findByText("tolu@example.com is on our team now: Hub.")).toBeTruthy();
    expect(setTeamRoles.mock.calls.at(-1)).toEqual(["new", ["hub_agent"]]);
    expect(screen.getByLabelText<HTMLInputElement>("Their email address").value).toBe("");
    expect([window.location.href, window.history.length]).toEqual([address, steps]);
  });

  it("says when nobody has an account with an address", async () => {
    await show();
    const nobody = "Nobody has an account with this address yet. They sign up at yummy247.com first.";
    findTeamMember.mockRejectedValueOnce(new ApiError(404, "not_found", nobody));
    find("who@example.com");
    expect(await screen.findByText(nobody)).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.change(screen.getByLabelText("Their email address"), { target: { value: "w@example.com" } });
    await waitFor(() => expect(screen.queryByText(nobody)).toBeNull());
  });

  it("reads one's own rights again after one's own roles were changed", async () => {
    await show();
    await screen.findByText("Bola Ade");
    expect(me).toHaveBeenCalledTimes(1);
    fireEvent.click(button("Change roles of Bola Ade"));
    fireEvent.click(role(/^Operations/));
    fireEvent.click(button("Save the roles"));
    await screen.findByText("Bola Ade is on our team now: Operations, Administrator.");
    await waitFor(() => expect(me).toHaveBeenCalledTimes(2));
  });

  it("can be asked for again when it could not be read, and may be empty", async () => {
    team.mockRejectedValueOnce(new ApiError(503, "unavailable", "The server is busy"));
    people = [];
    await show();
    expect(await screen.findByText("The server is busy")).toBeTruthy();
    fireEvent.click(button("Try again"));
    expect(await screen.findByText("Nobody is on the list yet")).toBeTruthy();
  });
});
