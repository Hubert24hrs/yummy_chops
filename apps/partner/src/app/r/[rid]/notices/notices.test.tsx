import { ApiError, type PersonalNotice } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { Suspense, type ComponentProps } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { noticePath } from "@/lib/notices";

configure({ asyncUtilTimeout: 4_000 });

const notice = (id: string, over: Partial<PersonalNotice> = {}): PersonalNotice => ({
  id, kind: "shop", title: "Payment received", body: "Order 6YXXN3: confirm it to start", data: { restaurant_id: "r-main", order_id: "o-1" },
  created_at: "2025-12-25T17:45:53Z", read_at: null, ...over,
});
const branch = (id: string, branch_name: string) => ({ role: "owner", restaurant: { id, name: "Ofada Hub", business_id: "YC-OFH-1", branch_name, area: branch_name } });
const api = {
  partner: { restaurants: vi.fn(async () => [branch("r-main", "Ikeja"), branch("r-lekki", "Lekki")]) },
  me: {
    notifications: vi.fn(async (_app: string): Promise<PersonalNotice[]> => []),
    readNotifications: vi.fn(async (_ids?: string[], _app?: string) => ({ unread: 0 })),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("next/link", () => ({ default: (props: ComponentProps<"a">) => <a {...props} /> }));

const { default: NoticesPage } = await import("./page");
const known = <T,>(value: T) => Object.assign(Promise.resolve(value), { status: "fulfilled", value });
function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}><Suspense fallback={<p>Loading</p>}><NoticesPage params={known({ rid: "r-main" })} /></Suspense></QueryClientProvider>,
  );
  return qc;
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("the page of a notice", () => {
  const to = (kind: string, data: Record<string, string>) => noticePath({ kind, data }, "r-main");

  it("is the order, the complaint or our team's answer, at the shop it came for", () => {
    expect(to("shop", { restaurant_id: "r-lekki", order_id: "o-1" })).toBe("/r/r-lekki/orders?order=o-1");
    // The ticket is the customer's: the shop can't open it, but it reads the complaint.
    expect(to("shop", { restaurant_id: "r-lekki", order_id: "o-1", ticket_id: "t-1" })).toBe("/r/r-lekki/complaints");
    expect(to("support", { restaurant_id: "r-lekki", ticket_id: "t-2", role: "shop", order_id: "o-1" })).toBe("/r/r-lekki/help/t-2");
    // The last one was ordered: it asks the shop to say on its menu when there is more.
    expect(to("shop", { restaurant_id: "r-lekki", order_id: "o-1", about: "menu" })).toBe("/r/r-lekki/menu");
    expect(to("shop", { restaurant_id: "r-lekki" })).toBe("/r/r-lekki/orders"); // suspended, or open again: the top of the page says which
  });

  it("is something that opens, also when the notice says little", () => {
    expect(to("support", { ticket_id: "t-2", role: "shop" })).toBe("/r/r-main/help/t-2");
    expect(to("support", {})).toBe("/r/r-main/help");
    expect(to("shop", {})).toBe("/r/r-main/orders");
    expect(to("something_new", { order_id: "" })).toBe("/r/r-main/orders");
    expect(to("business", { business_id: "YCB-1" })).toBe("/r/r-main/business"); // the bank account
  });
});

describe("the list of notices", () => {
  it("shows what is new, says for which branch it is, and marks everything as read", async () => {
    api.me.notifications.mockResolvedValueOnce([
      notice("n-1", { title: "A customer reported a problem", data: { restaurant_id: "r-lekki", ticket_id: "t-1", order_id: "o-1" } }),
      notice("n-2", { read_at: "2025-12-25T18:00:00Z" }),
    ]);
    const qc = show();
    const [fresh, old] = await screen.findAllByRole("link");
    expect(fresh!.getAttribute("href")).toBe("/r/r-lekki/complaints");
    await waitFor(() => expect(fresh!.textContent).toBe("A customer reported a problem NewOrder 6YXXN3: confirm it to start25 Dec, 6:45 PM · Ofada Hub, Lekki branch"));
    expect(old!.textContent).toBe("Payment received Order 6YXXN3: confirm it to start25 Dec, 6:45 PM");
    expect(api.me.notifications).toHaveBeenCalledWith("shop");
    await waitFor(() => expect(qc.getQueryData(["unread-notices"])).toEqual({ unread: 0 })); // the dot in the header goes
    expect(api.me.readNotifications.mock.calls).toEqual([[undefined, "shop"]]);
    expect(screen.getByText("New")).toBeTruthy(); // it still stands out: it was not seen before
  });

  it("says that there are older ones when the server sent as many as it does at most", async () => {
    const many = (n: number) => Array.from({ length: n }, (_, i) => notice(`n-${i}`, { read_at: "2025-12-25T18:00:00Z" }));
    api.me.notifications.mockResolvedValueOnce(many(50));
    show();
    expect(await screen.findByText("These are the newest 50.")).toBeTruthy();
    cleanup();
    api.me.notifications.mockResolvedValueOnce(many(49));
    show();
    expect(await screen.findAllByRole("link")).toHaveLength(49);
    expect(screen.queryByText(/newest/)).toBeNull();
  });

  it("asks for nothing when all of it was read, and copes with a refusal", async () => {
    api.me.notifications.mockResolvedValueOnce([notice("n-2", { read_at: "2025-12-25T18:00:00Z" })]);
    show();
    await screen.findByRole("link");
    expect(api.me.readNotifications).not.toHaveBeenCalled();
    cleanup();
    api.me.notifications.mockResolvedValueOnce([notice("n-1")]);
    api.me.readNotifications.mockRejectedValueOnce(new ApiError(500, "internal_error", "Something went wrong"));
    show();
    await waitFor(() => expect(api.me.readNotifications).toHaveBeenCalled());
    expect(await screen.findByText("Payment received")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("says that there is nothing yet, or that it can't be read", async () => {
    api.me.notifications.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops.")).mockResolvedValueOnce([]);
    show();
    expect(await screen.findByText("We couldn't reach Yummy Chops.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("News about your orders shows up here.")).toBeTruthy();
  });
});
