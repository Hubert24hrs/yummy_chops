import { ApiError, type ShopPerson, type ShopRole, type TeamMember } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

const person = (over: Partial<ShopPerson> = {}): ShopPerson => ({ uid: "o1", name: "Ola Bello", email: "ola@example.com", email_verified: true, disabled: false, role: "owner", ...over });
const TOLU = { uid: "t1", name: null, email: "tolu@example.com", email_verified: true, phone: null, disabled: false, roles: [], restaurant_roles: { r2: "manager" } } as TeamMember;
let people: ShopPerson[];
const shopPeople = vi.fn(async (_id: string) => people);
const findTeamMember = vi.fn(async (_email: string) => TOLU);
const setShopRole = vi.fn(async (_id: string, uid: string, role: ShopRole | null) => {
  const after = { ...(people.find((p) => p.uid === uid) ?? person({ uid, name: null, email: "tolu@example.com" })), role };
  people = [...people.filter((p) => p.uid !== uid), ...(role ? [after] : [])];
  return after;
});
vi.mock("@/lib/api", () => ({ useApi: () => ({ admin: { shopPeople, findTeamMember, setShopRole } }) }));

const { ShopPeople } = await import("./people");
const show = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><ShopPeople id="r1" /></QueryClientProvider>);
const button = (name: string) => screen.getByRole<HTMLButtonElement>("button", { name });
const press = (name: string) => { button(name).focus(); fireEvent.click(button(name)); };
const role = (name: RegExp) => screen.getByRole<HTMLInputElement>("radio", { name });
const list = () => screen.queryAllByRole("listitem").map((li) => li.textContent);
async function find() {
  fireEvent.change(await screen.findByLabelText("Their email address"), { target: { value: " tolu@example.com " } });
  press("Find their account");
  return screen.findByRole("dialog", { name: "What may tolu@example.com do here?" });
}

beforeEach(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
  people = [person()];
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("who works at a shop", () => {
  it("adds somebody by the address of their account, with a role that says what it is good for", async () => {
    show();
    const dialog = await find();
    expect(findTeamMember.mock.calls).toEqual([["tolu@example.com"]]);
    expect(within(dialog).getAllByRole("radio")).toHaveLength(3); // nothing to take away yet
    expect(within(dialog).getAllByRole<HTMLInputElement>("radio").some((r) => r.checked)).toBe(false); // a manager, but of another shop
    expect(button("Save").disabled).toBe(true);
    fireEvent.click(role(/^Staff Takes orders and gets them ready/));
    expect(dialog.textContent).toContain("They sign in to the shops' website with this account.");
    const save = button("Save");
    fireEvent.click(save);
    fireEvent.click(save);
    expect((await screen.findByText("tolu@example.com works here now: Staff.")).getAttribute("role")).toBe("status");
    expect(setShopRole.mock.calls).toEqual([["r1", "t1", "staff"]]);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(list()).toEqual(["Ola Belloola@example.comOwnerChange", "tolu@example.comStaffChange"]);
    expect(screen.getByLabelText<HTMLInputElement>("Their email address").value).toBe("");
  });

  it("asks a second question before somebody reaches the shop's money", async () => {
    show();
    await find();
    fireEvent.click(role(/^Owner/));
    expect(within(screen.getByRole("alert")).getByText("Make tolu@example.com an owner?")).toBeTruthy();
    expect(button("Save").disabled).toBe(true);
    fireEvent.click(screen.getByRole("checkbox", { name: "Yes, they are an owner" }));
    fireEvent.click(role(/^Manager/));
    expect(screen.queryByRole("alert")).toBeNull();
    fireEvent.click(role(/^Owner/)); // the yes was for before
    expect(button("Save").disabled).toBe(true);
    fireEvent.click(screen.getByRole("checkbox", { name: "Yes, they are an owner" }));
    fireEvent.click(button("Save"));
    await screen.findByText("tolu@example.com works here now: Owner.");
  });

  it("takes somebody off, and says so when the shop would have no owner left", async () => {
    people = [person(), person({ uid: "k1", name: "Kemi", email: null, role: "staff" })];
    show();
    await screen.findByText("Kemi");
    press("Change what Kemi may do");
    fireEvent.click(role(/^Doesn't work here any more/));
    expect(screen.getByText("They are signed out everywhere, and have to sign in again.")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
    fireEvent.click(button("Save"));
    await screen.findByText("Kemi can't open this shop any more.");
    expect(setShopRole.mock.calls).toEqual([["r1", "k1", null]]);

    press("Change what Ola Bello may do");
    fireEvent.click(role(/^Manager/));
    expect(screen.getByText("Leave the shop without an owner?")).toBeTruthy();
    expect(button("Save").disabled).toBe(true);
    fireEvent.click(screen.getByRole("checkbox", { name: "Yes, it has no owner for now" }));
    fireEvent.click(role(/^Doesn't work here any more/));
    fireEvent.click(screen.getByRole("checkbox", { name: "Yes, it has no owner for now" }));
    fireEvent.click(button("Save"));
    expect(await screen.findByText("Nobody can open this shop")).toBeTruthy();
  });

  it("doesn't ask when another owner stays", async () => {
    people = [person(), person({ uid: "o2", name: "Ade" })];
    show();
    await screen.findByText("Ade");
    press("Change what Ade may do");
    fireEvent.click(role(/^Doesn't work here any more/));
    expect(screen.queryByRole("alert")).toBeNull();
    expect(button("Save").disabled).toBe(false);
  });

  it("says why it was refused and stays open; the way out gives the focus back", async () => {
    show();
    await find();
    fireEvent.click(role(/^Staff/));
    setShopRole.mockRejectedValueOnce(new ApiError(422, "validation_failed", "This address is not confirmed yet: somebody else may have typed it."));
    fireEvent.click(button("Save"));
    expect(await screen.findByText(/^This address is not confirmed yet/)).toBeTruthy();
    fireEvent.click(button("Cancel"));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(button("Find their account"));
    expect(list()).toHaveLength(1);
  });

  it("can be asked for again when it could not be read", async () => {
    shopPeople.mockRejectedValueOnce(new ApiError(503, "unavailable", "The server is busy"));
    show();
    expect(await screen.findByText("The server is busy")).toBeTruthy();
    expect(screen.queryByLabelText("Their email address")).toBeNull();
    press("Try again");
    await waitFor(() => expect(list()).toHaveLength(1));
  });
});

it("a manager and the staff may do what the server lets them", () => {
  const rules = readFileSync(resolve(import.meta.dirname, "../../../../../../../services/api/src/gudmeal_api/security/rbac.py"), "utf-8");
  const abilities = (who: string) => [...rules.match(new RegExp(`"${who}": frozenset\\(\\{(.*?)\\}\\)`))![1]!.matchAll(/"(\w+)"/g)].map(([, what]) => what);
  // Another ability needs other words in SHOP_ROLES.
  expect(["owner", "manager", "staff"].map(abilities)).toEqual([
    ["orders", "menu", "settings", "finance", "analytics"], ["orders", "menu", "settings", "analytics"], ["orders", "menu_availability"],
  ]);
});
