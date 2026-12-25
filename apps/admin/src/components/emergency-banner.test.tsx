import type { Emergency } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/** A rider's emergency shows on every Command Centre page, with sound, until someone takes it. */
const alert: Emergency = {
  id: "t1", status: "escalated", description: "A car hit my bike", created_at: "2026-12-24T18:00:00Z", order_id: "o1",
  location: { lat: 6.4478, lng: 3.4723 }, location_age_seconds: 40,
  rider: { uid: "r1", name: "Chidi Okafor", phone: "+2348099999999", vehicle: "motorcycle" },
};
let open: Emergency[] = [];
const api = { admin: { emergencies: vi.fn(async () => open), resolveTicket: vi.fn(async (_id: string, _body: object) => ({})) } };
const sound = vi.fn();
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("@/lib/alarm", () => ({ soundAlarm: sound }));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: ReactNode }) => <a href={href}>{children}</a> }));

const { EmergencyBanner } = await import("./emergency-banner");
const show = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><EmergencyBanner /></QueryClientProvider>);

beforeEach(() => { open = [alert]; vi.clearAllMocks(); document.title = "Command Centre"; });
afterEach(cleanup);

describe("rider emergencies", () => {
  it("say who, where, since when and on which order, and sound the alarm", async () => {
    show();
    const box = await screen.findByRole("alert");
    expect(box.textContent).toContain("Chidi Okafor");
    expect(box.textContent).toContain("A car hit my bike");
    expect(box.textContent).toContain("40 seconds ago");
    expect(screen.getByRole("link", { name: /Call \+2348099999999/ }).getAttribute("href")).toBe("tel:+2348099999999");
    expect(screen.getByRole("link", { name: /See on the map/ }).getAttribute("href")).toContain("6.4478,3.4723");
    expect(screen.getByRole("link", { name: /Order/ }).getAttribute("href")).toBe("/orders/o1");
    expect(sound).toHaveBeenCalled();
    expect(document.title).toContain("EMERGENCY");
  });

  it("an old or undated position is never shown as where the rider is now", async () => {
    open = [{ ...alert, location_age_seconds: 3 * 3600 }, { ...alert, id: "t2", location_age_seconds: null }, { ...alert, id: "t3", location: null, location_age_seconds: null }];
    show();
    const boxes = await screen.findAllByRole("alert");
    expect(boxes[0]!.textContent).toContain("3 hours ago: may have moved");
    expect(boxes[1]!.textContent).toContain("time unknown: may have moved");
    expect(boxes[2]!.textContent).toContain("Position unknown");
  });

  it("go quiet once someone has taken them, and stay until they are dealt with", async () => {
    show();
    api.admin.resolveTicket.mockImplementationOnce(async () => { open = [{ ...alert, status: "in_progress" }]; return {}; });
    fireEvent.click(await screen.findByRole("button", { name: "I'm on it" }));
    await waitFor(() => expect(api.admin.resolveTicket).toHaveBeenCalledWith("t1", expect.objectContaining({ status: "in_progress" })));
    expect(await screen.findByText(/Being handled/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "I'm on it" })).toBeNull();
    expect(document.title).toBe("Command Centre");
    fireEvent.click(screen.getByRole("button", { name: "The rider is safe" }));
    await waitFor(() => expect(api.admin.resolveTicket).toHaveBeenLastCalledWith("t1", expect.objectContaining({ status: "resolved" })));
  });

  it("show nothing when there are none", async () => {
    open = [];
    show();
    await waitFor(() => expect(api.admin.emergencies).toHaveBeenCalled());
    expect(screen.queryByRole("alert")).toBeNull();
    expect(sound).not.toHaveBeenCalled();
  });

  it("say so when the alerts cannot be read: a quiet page must not look like a safe one", async () => {
    api.admin.emergencies.mockRejectedValue(new Error("offline"));
    show();
    expect((await screen.findByRole("status")).textContent).toContain("Emergency alerts can't be checked right now");
    api.admin.emergencies.mockImplementation(async () => open);
  });
});
