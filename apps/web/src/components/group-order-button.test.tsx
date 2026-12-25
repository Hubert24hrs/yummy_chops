import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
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
const user = { uid: "u1", isAnonymous: true, phoneNumber: null };
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user }) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const { GroupOrderButton } = await import("./group-order-button");
const { LocationProvider } = await import("@/lib/location");

function open() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><LocationProvider><GroupOrderButton restaurantId="r1" canOrder /></LocationProvider></QueryClientProvider>);
  fireEvent.click(screen.getByRole("button", { name: /Order with friends/ }));
}
const start = () => screen.getByRole("button", { name: "Start and get a code" }) as HTMLButtonElement;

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

  it("starts with the saved address and its number", async () => {
    saved = [{ id: "a1", label: "Home", line1: "5 Admiralty Way", area: "Lekki Phase 1", location: { lat: 6.4478, lng: 3.4723 }, contact_phone: "+2348035550000" }];
    open();
    await waitFor(() => expect((screen.getByLabelText("Phone number") as HTMLInputElement).value).toBe("+2348035550000"));
    fireEvent.click(start());
    await waitFor(() => expect(api.groups.create).toHaveBeenCalled());
    expect(api.groups.create.mock.calls[0]![0].delivery_address).toMatchObject({ id: "a1", contact_phone: "+2348035550000" });
  });

  it("can use the exact address", async () => {
    open();
    fireEvent.change(await screen.findByRole("combobox", { name: /exact address/i }), { target: { value: "14 Chevron" } });
    fireEvent.mouseDown(await screen.findByRole("option", { name: /14 Chevron Drive/ }));
    await waitFor(() => expect((screen.getByLabelText("Street address") as HTMLInputElement).value).toBe("14 Chevron Drive"));
    fireEvent.change(screen.getByLabelText("Phone number"), { target: { value: "0803 123 4567" } });
    fireEvent.click(start());
    await waitFor(() => expect(api.groups.create).toHaveBeenCalled());
    expect(api.groups.create.mock.calls[0]![0].delivery_address).toMatchObject({ location: { lat: 6.4409, lng: 3.5362 }, place_id: "p1" });
  });

  it("needs neither for pickup", async () => {
    open();
    fireEvent.click(await screen.findByRole("radio", { name: "Pickup" }));
    expect(start().disabled).toBe(false);
  });
});
