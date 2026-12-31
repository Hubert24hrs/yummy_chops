import { ApiError, type PersonalNotice } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ComponentProps } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 });

let list: PersonalNotice[] = [];
let unread = 0;
const api = {
  me: {
    notifications: vi.fn(async (_app: string) => list),
    unreadNotifications: vi.fn(async (_app: string) => ({ unread })),
    readNotifications: vi.fn(async (_ids: string[] | undefined, _app: string) => ({ unread: 0 })),
  },
};
const auth = { user: { uid: "ada" }, sessionEnded: false, guestError: null, retryGuest: vi.fn() };
vi.mock("@/lib/auth", () => ({ useAuth: () => auth }));
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("next/link", () => ({ default: (props: ComponentProps<"a">) => <a {...props} /> }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

const { default: NoticesPage } = await import("./page");
const { NoticeBell } = await import("@/components/notice-bell");

function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><header><NoticeBell /></header><main><NoticesPage /></main></QueryClientProvider>);
  return qc;
}
const rows = async () => within(await within(screen.getByRole("main")).findByRole("list")).findAllByRole("listitem");

/** As the server answered on 25 December 2026. */
const delivered: PersonalNotice = {
  id: "n1", kind: "order", title: "Delivered", body: "Enjoy your meal from Jollof Junction!", data: { order_id: "o1", status: "delivered" },
  created_at: "2025-12-25T17:46:06.752941Z", read_at: null,
};

beforeEach(() => {
  unread = 2;
  list = [
    { ...delivered, id: "n0", kind: "rewards", title: "You earned 45 points", body: "For your order from Jollof Junction", data: {} },
    delivered,
    { ...delivered, id: "n2", title: "On the way", read_at: "2025-12-25T17:47:00Z" },
    { ...delivered, id: "n3", kind: "application", title: "We read your application", data: {}, read_at: "2025-12-25T17:47:00Z" },
  ];
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("the bell", () => {
  it("has a dot while something is new, and says how many", async () => {
    const qc = show();
    const bell = await screen.findByRole("link", { name: "Notices, 2 new" });
    expect(bell.getAttribute("href")).toBe("/notices");
    expect(bell.querySelectorAll("span")).toHaveLength(1);
    act(() => { qc.setQueryData(["unread-notices"], { unread: 0 }); });
    await waitFor(() => expect(bell.getAttribute("aria-label")).toBe("Notices"));
    expect(bell.querySelectorAll("span")).toHaveLength(0);
  });
});

describe("the page Notices", () => {
  it("shows the news with its time, and a tap opens what it is about", async () => {
    show();
    const [points, order, , application] = await rows();
    expect(order!.textContent).toBe("DeliveredNewEnjoy your meal from Jollof Junction!25 Dec, 6:46 PM");
    expect(within(order!).getByRole("link").getAttribute("href")).toBe("/orders/o1");
    expect(within(points!).getByRole("link").getAttribute("href")).toBe("/rewards");
    expect(within(application!).queryByRole("link")).toBeNull(); // the website has no page for it
    expect(api.me.notifications).toHaveBeenCalledWith("customer");
  });

  it("marks all as read once they were shown, and what was new stays marked while the page is open", async () => {
    show();
    const marks = async () => (await rows()).map((row) => Boolean(within(row).queryByText("New")));
    expect(await marks()).toEqual([true, true, false, false]);
    await waitFor(() => expect(api.me.readNotifications).toHaveBeenCalledWith(undefined, "customer")); // also the ones that are not on the page
    expect(await screen.findByRole("link", { name: "Notices" })).toBeTruthy(); // the dot is gone
    expect(await marks()).toEqual([true, true, false, false]);
    expect(api.me.readNotifications).toHaveBeenCalledTimes(1);
  });

  it("does not ask for ever when they can't be marked", async () => {
    api.me.readNotifications.mockRejectedValue(new Error("offline"));
    const qc = show();
    await waitFor(() => expect(api.me.readNotifications).toHaveBeenCalledTimes(1));
    await act(() => qc.refetchQueries({ queryKey: ["notices"] }));
    expect(api.me.readNotifications).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("link", { name: "Notices, 2 new" })).toBeTruthy();
    api.me.readNotifications.mockResolvedValue({ unread: 0 });
  });

  it("says so when there are none, and when they could not be read", async () => {
    list = [];
    show();
    expect(await screen.findByText("Nothing yet")).toBeTruthy();
    expect(screen.getByText("News about your orders shows up here.")).toBeTruthy();
    expect(api.me.readNotifications).not.toHaveBeenCalled();
    cleanup();

    api.me.notifications.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops. Check your connection and try again."));
    show();
    expect((await screen.findByRole("alert")).textContent).toContain("We couldn't reach Yummy Chops");
    list = [delivered];
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await rows()).toHaveLength(1);
  });
});
