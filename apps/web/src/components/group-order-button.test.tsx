import { ApiError } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/**
 * A group order's address is fixed when it starts, and the rider needs a number to call: without one the order was
 * refused only at the end, after everyone had paid their share (audit of 24 December 2026).
 */
const push = vi.fn();
let saved: object[] = [];
const place = {
  place: { place_id: "p1", formatted_address: "14 Chevron Drive", area: "Lekki Phase 1", city: "lagos", location: { lat: 6.4409, lng: 3.5362 }, precision: "rooftop" },
  serviceable: true,
};
const api = {
  me: { addresses: vi.fn(async () => saved) },
  groups: { create: vi.fn(async (_body: Record<string, any>) => ({ id: "g1" })) },
  places: { suggestions: vi.fn(async () => ({ suggestions: [{ place_id: "p1", title: "14 Chevron Drive", subtitle: "Lekki" }] })), details: vi.fn(async () => place), reverse: vi.fn() },
};
let user: { uid: string; isAnonymous: boolean; phoneNumber: null; displayName: string | null } = { uid: "u1", isAnonymous: true, phoneNumber: null, displayName: "Ada" };
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user }) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const { GroupOrderButton } = await import("./group-order-button");
const { LocationProvider } = await import("@/lib/location");

function open(over: object = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const shop = { id: "r1", name: "Jollof Junction", supports_delivery: true, supports_pickup: true, ...over };
  render(<QueryClientProvider client={qc}><LocationProvider><GroupOrderButton shop={shop} canOrder /></LocationProvider></QueryClientProvider>);
  fireEvent.click(screen.getByRole("button", { name: /Order with friends/ }));
}
const start = () => screen.getByRole("button", { name: "Start and get a code" }) as HTMLButtonElement;
const home = { id: "a1", label: "Home", line1: "5 Admiralty Way", area: "Lekki Phase 1", location: { lat: 6.4478, lng: 3.4723 }, contact_phone: "+2348035550000" };
const choice = () => screen.getByLabelText<HTMLSelectElement>("Deliver to");

// jsdom has no dialogs of its own.
HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.open = true; };
HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.open = false; };

beforeEach(() => { saved = []; window.localStorage.clear(); vi.clearAllMocks(); });
afterEach(cleanup);

describe("starting a group order", () => {
  it("asks for the number the rider calls before friends are invited", async () => {
    open();
    fireEvent.change(await screen.findByLabelText("Street address"), { target: { value: "5 Admiralty Way" } });
    expect(start().disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Phone number"), { target: { value: "0803 123" } });
    expect(start().disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("Phone number"), { target: { value: "0803 123 4567" } });
    fireEvent.click(start());
    await waitFor(() => expect(push).toHaveBeenCalledWith("/group/g1"));
    expect(api.groups.create.mock.calls[0]![0].delivery_address).toMatchObject({ line1: "5 Admiralty Way", contact_phone: "+2348031234567" });
  });

  it("the dialog is announced by its name", () => {
    open();
    expect(screen.getByRole("dialog", { name: "Start a group order" })).toBeTruthy();
  });

  it("starts with the saved address and its number", async () => {
    saved = [{ ...home, estate: "Test Estate", building: "Block C, flat 4", gate: "Gate 2" }];
    open();
    await waitFor(() => expect((screen.getByLabelText("Phone number") as HTMLInputElement).value).toBe("+2348035550000"));
    expect(screen.getByRole("option", { name: "Home · Block C, flat 4, 5 Admiralty Way, Test Estate, Lekki Phase 1" })).toBeTruthy();
    act(() => { start().click(); start().click(); }); // before anything is drawn in between
    await waitFor(() => expect(push).toHaveBeenCalled());
    expect(api.groups.create).toHaveBeenCalledTimes(1);
    expect(api.groups.create.mock.calls[0]![0].delivery_address).toMatchObject({ id: "a1", contact_phone: "+2348035550000", estate: "Test Estate", building: "Block C, flat 4", gate: "Gate 2" });
  });

  it("can use the exact address", async () => {
    open();
    fireEvent.change(await screen.findByRole("combobox", { name: /exact address/i }), { target: { value: "14 Chevron" } });
    fireEvent.mouseDown(await screen.findByRole("option", { name: /14 Chevron Drive/ }, { timeout: 4000 }));
    await waitFor(() => expect((screen.getByLabelText("Street address") as HTMLInputElement).value).toBe("14 Chevron Drive"));
    fireEvent.change(screen.getByLabelText("Phone number"), { target: { value: "0803 123 4567" } });
    fireEvent.change(screen.getByLabelText("House, block, floor or flat (optional)"), { target: { value: "Second floor " } });
    fireEvent.click(start());
    await waitFor(() => expect(api.groups.create).toHaveBeenCalled());
    expect(api.groups.create.mock.calls[0]![0].delivery_address).toMatchObject({
      location: { lat: 6.4409, lng: 3.5362 }, place_id: "p1", building: "Second floor", estate: null, gate: null,
    });
  });

  it("can go to a new address, also for somebody who has saved ones", async () => {
    saved = [home];
    open();
    await waitFor(() => expect(choice().value).toBe("a1"));
    fireEvent.change(choice(), { target: { value: "new" } });
    fireEvent.change(await screen.findByLabelText("Street address"), { target: { value: "12 Test Street" } });
    expect(choice().value).toBe("new");
    fireEvent.click(start());
    await waitFor(() => expect(api.groups.create).toHaveBeenCalled());
    expect(api.groups.create.mock.calls[0]![0].delivery_address).toMatchObject({ line1: "12 Test Street", contact_phone: "+2348035550000" });
  });

  it("saved addresses that could not be read are not \"none\": says so, and reads them again", async () => {
    saved = [home];
    api.me.addresses.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    open();
    expect(await screen.findByText("We couldn't load your saved addresses. We couldn't reach Yummy Chops.")).toBeTruthy();
    expect(screen.getByLabelText("Street address")).toBeTruthy(); // a new one can be typed all the same
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(choice().value).toBe("a1"));
    expect(screen.queryByText(/We couldn't load/)).toBeNull();
  });

  it("what is being typed stays when the saved addresses come late", async () => {
    let arrive!: (list: object[]) => void;
    api.me.addresses.mockReturnValueOnce(new Promise((done) => { arrive = done; }));
    open();
    fireEvent.change(await screen.findByLabelText("Street address"), { target: { value: "12 Test Street" } });
    await act(async () => arrive([home]));
    expect(await screen.findByRole("option", { name: /^Home/ })).toBeTruthy();
    expect(choice().value).toBe("new");
    expect(screen.getByLabelText<HTMLInputElement>("Street address").value).toBe("12 Test Street");
  });

  it("asks somebody without a name for one, so that friends know whose dishes are whose", async () => {
    const ada = user;
    user = { ...ada, displayName: null };
    open();
    fireEvent.click(await screen.findByRole("radio", { name: "Pickup" }));
    fireEvent.click(start());
    expect(screen.getByRole("alert").textContent).toBe("Enter your name");
    expect(api.groups.create).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("Your name"), { target: { value: "Ngozi" } });
    fireEvent.click(start());
    await waitFor(() => expect(api.groups.create).toHaveBeenCalled());
    expect(api.groups.create.mock.calls[0]![0].name).toBe("Ngozi");
    cleanup();
    user = ada; // a name from Profile counts
    open();
    expect(screen.queryByLabelText("Your name")).toBeNull();
  });

  it("needs neither for pickup", async () => {
    open();
    fireEvent.click(await screen.findByRole("radio", { name: "Pickup" }));
    expect(start().disabled).toBe(false);
  });

  it("offers only the ways that the shop has: it can't be changed once friends have joined", async () => {
    open({ supports_pickup: false });
    expect(screen.getByText("Jollof Junction does not offer pickup")).toBeTruthy();
    expect(screen.getByRole<HTMLButtonElement>("radio", { name: "Pickup" }).disabled).toBe(true);
    expect(screen.getByLabelText("Phone number")).toBeTruthy();
    cleanup();

    open({ supports_delivery: false });
    expect(screen.getByText("Jollof Junction does not offer delivery")).toBeTruthy();
    expect(screen.getByRole("radio", { name: "Pickup" }).getAttribute("aria-checked")).toBe("true");
    expect(screen.queryByLabelText("Phone number")).toBeNull();
    fireEvent.click(start());
    await waitFor(() => expect(api.groups.create).toHaveBeenCalled());
    expect(api.groups.create.mock.calls[0]![0]).toMatchObject({ restaurant_id: "r1", fulfillment: "pickup", delivery_address: null });
  });
});
