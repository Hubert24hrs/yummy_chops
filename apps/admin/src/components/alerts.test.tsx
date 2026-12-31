import { ApiError, type WatchAlert } from "@gudmeal/api-client";
import { onlineManager, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

/** What needs a person now, as `GET /v1/admin/alerts` answers (ADR-0040). */
const alert = (over: Partial<WatchAlert> = {}): WatchAlert => ({
  id: "watch-prep_late-o1", rule: "prep_late", title: "An order is not ready in time", text: "Jollof Junction should have order MX8DDT ready by now.",
  priority: "high", status: "open", minutes: 11, created_at: "2026-12-25T13:01:58Z", order_id: "o1", order_code: "MX8DDT",
  shop: { id: "r1", name: "Jollof Junction", phone: "+2348000000101" }, rider: { id: "u1", name: "Chidi Okafor", phone: "+2348000000200" },
  assigned_name: null, resolution: null, notes: [], ...over,
});
let items: WatchAlert[] = [];
let permissions: string[] = [];
const api = {
  me: { get: vi.fn(async () => ({ permissions })) },
  admin: {
    alerts: vi.fn(async () => ({ items, counts: { normal: 0, high: items.length, urgent: 0 } })),
    updateAlert: vi.fn(async (_id: string, _body: object) => ({})),
    openIncident: vi.fn(async (_body: object) => ({})),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("next/link", () => ({ default: ({ href, children }: { href: string; children: ReactNode }) => <a href={href}>{children}</a> }));

const { AlertCard, howLong, IncidentDialog, OpenAlerts } = await import("./alerts");
const show = (page: ReactNode) => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>{page}</QueryClientProvider>,
);

beforeEach(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
  items = [alert()];
  permissions = ["support:manage"];
});
afterEach(() => { cleanup(); onlineManager.setOnline(true); vi.clearAllMocks(); });

describe("the open alerts", () => {
  it("say what is wrong, how urgent it is and for how long, and whom to call", async () => {
    show(<OpenAlerts />);
    const card = within(await screen.findByRole("article", { name: "An order is not ready in time" }));
    expect(card.getByText("High")).toBeTruthy();
    expect(card.getByText("For 11 min")).toBeTruthy();
    expect(card.getByText("Jollof Junction should have order MX8DDT ready by now.")).toBeTruthy();
    expect(card.getByRole("link", { name: "Order #MX8DDT" }).getAttribute("href")).toBe("/orders/o1");
    expect(card.getByRole("link", { name: "Call Jollof Junction" }).getAttribute("href")).toBe("tel:+2348000000101");
    expect(card.getByRole("link", { name: "Call Chidi Okafor" }).getAttribute("href")).toBe("tel:+2348000000200");
    expect([0, 59, 65, 60 * 47, 60 * 72].map(howLong)).toEqual(["0 min", "59 min", "1 h 5 min", "47 h 0 min", "3 days"]);
  });

  it("are taken once, however often the button is pressed, and then say who is on it", async () => {
    show(<OpenAlerts />);
    const take = await screen.findByRole("button", { name: "I'm on it" });
    api.admin.updateAlert.mockImplementationOnce(async () => {
      items = [alert({ status: "in_progress", assigned_name: "Ada", notes: [{ at: "2026-12-25T13:14:00Z", by: "Ada", text: "I'm on it" }] })];
      return {};
    });
    fireEvent.click(take);
    fireEvent.click(take);
    expect(await screen.findByText("Ada is on it")).toBeTruthy();
    expect(api.admin.updateAlert.mock.calls).toEqual([["watch-prep_late-o1", { status: "in_progress" }]]);
    expect(screen.queryByRole("button", { name: "I'm on it" })).toBeNull();
    expect(screen.getByRole("listitem").textContent).toMatch(/2:14 PM, Ada: I'm on it$/);
  });

  it("say at once that an answer did not go out, and do not send it later by themselves", async () => {
    show(<OpenAlerts />);
    const take = await screen.findByRole("button", { name: "I'm on it" });
    onlineManager.setOnline(false); // the browser knows it
    api.admin.updateAlert.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    fireEvent.click(take);
    expect(await screen.findByText("We couldn't reach Yummy Chops.")).toBeTruthy();
    expect(take).toHaveProperty("disabled", false);
    onlineManager.setOnline(true);
    await new Promise((later) => setTimeout(later, 20));
    expect(api.admin.updateAlert).toHaveBeenCalledTimes(1);
  });

  it("are solved with a note, which stays when the server says no", async () => {
    show(<OpenAlerts />);
    fireEvent.click(await screen.findByRole("button", { name: "Solved" }));
    fireEvent.click(screen.getByRole("button", { name: "Not yet" }));
    expect(api.admin.updateAlert).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Solved" }));
    fireEvent.change(screen.getByLabelText("What did you do? (optional)"), { target: { value: " Called the shop, it is ready now " } });
    api.admin.updateAlert.mockRejectedValueOnce(new ApiError(409, "invalid_transition", "This alert is closed already"));
    fireEvent.click(screen.getByRole("button", { name: "It is solved" }));
    expect((await screen.findByRole("alert")).textContent).toBe("This alert is closed already");
    expect(screen.getByLabelText<HTMLTextAreaElement>("What did you do? (optional)").value).toContain("Called the shop");
    items = [];
    fireEvent.click(screen.getByRole("button", { name: "It is solved" }));
    await waitFor(() => expect(api.admin.updateAlert).toHaveBeenLastCalledWith("watch-prep_late-o1", { status: "resolved", note: "Called the shop, it is ready now" }));
    expect(await screen.findByText("Nothing needs anybody right now.")).toBeTruthy();
  });

  it("show the first ones of many, and all of them when asked", async () => {
    items = Array.from({ length: 8 }, (_, i) => alert({ id: `a${i}` }));
    show(<OpenAlerts />);
    expect(await screen.findAllByRole("article")).toHaveLength(6);
    fireEvent.click(screen.getByRole("button", { name: "Show all 8" }));
    expect(screen.getAllByRole("article")).toHaveLength(8);
  });

  it("can be asked for again when they could not be read", async () => {
    api.admin.alerts.mockRejectedValueOnce(new ApiError(503, "unavailable", "The server is busy"));
    show(<OpenAlerts />);
    expect(await screen.findByText("The server is busy")).toBeTruthy();
    expect(screen.queryByText("Nothing needs anybody right now.")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("article")).toBeTruthy();
  });

  it("are not asked for, or shown, for a role that may not see them", async () => {
    permissions = ["orders:read_all"];
    const { container } = show(<OpenAlerts />);
    await waitFor(() => expect(api.me.get).toHaveBeenCalled());
    await new Promise((done) => setTimeout(done, 20));
    expect(container.textContent).toBe("");
    expect(api.admin.alerts).not.toHaveBeenCalled();
  });

  it("that are over say how it ended, and have nothing left to press", () => {
    show(<>
      <AlertCard alert={alert({ status: "resolved", resolution: "Ended by itself: it is ready", notes: [{ at: "2026-12-25T13:20:00Z", by: "watch", text: "Ended by itself: it is ready" }] })} />
      <AlertCard alert={alert({ id: "old", title: "Older", status: "resolved", resolution: "Solved by Ada" })} />
    </>);
    const [first, older] = screen.getAllByRole("article");
    expect(within(first!).getAllByText(/Ended by itself: it is ready/)).toHaveLength(1);
    expect(first!.textContent).not.toContain("watch");
    expect(older!.textContent).toContain("Solved by Ada");
    expect(screen.queryAllByRole("button")).toEqual([]);
  });

  it.each([
    ["refund_waiting", "A refund is waiting", "The refund of ₦5,500 for order MX8DDT has waited for a decision for more than a day. Decide about it on the Refunds page.", "Refunds", "/refunds"],
    ["payment_check", "A payment does not fit", "₦17,720 was to be paid for order MX8DDT, and the payment YC-2 is not that. ₦17,670 arrived. Decide about it on the Payments page.", "Payments", "/payments?status=flagged"],
    ["chargeback", "A customer's bank wants the money back", "The payment YC-3 for order MX8DDT is disputed: ₦17,720. Answer by 1:00 AM on 28 December. Answer on the payment provider's Disputes page, with what the order's page says about the delivery.", "Payments", "/payments"],
    ["books_differ", "The books don't match the payment provider", "The payment provider refunded ₦500 of the payment YC-4, and we know nothing about it.", "Checks", "/checks"],
  ])("about money (%s) lead to where it is dealt with, and to the order", (rule, title, text, place, href) => {
    const { rerender } = show(<AlertCard alert={alert({ rule, title, text, shop: null, rider: null })} />);
    const card = within(screen.getByRole("article", { name: title }));
    expect(card.getByText(text)).toBeTruthy(); // as it is: the last day to answer a bank is in it
    const links = () => screen.getAllByRole("link").map((a) => [a.textContent, a.getAttribute("href")]);
    expect(links()).toEqual([["Order #MX8DDT", "/orders/o1"], [place, href]]);
    rerender(<QueryClientProvider client={new QueryClient()}><AlertCard alert={alert({ rule, title, text, shop: null, rider: null, order_id: null, order_code: null })} /></QueryClientProvider>);
    expect(links()).toEqual([[place, href]]); // a payment for Plus, or a whole day of the books
  });

  it("about an order that waits for a decision lead to its page, where somebody can decide", () => {
    show(<AlertCard alert={alert({ rule: "under_review", title: "An order waits for a decision", text: "Order MX8DDT is under review, and nobody has decided about it for hours. Refund the customer or complete the order on its page.", shop: null, rider: null })} />);
    expect(screen.getAllByRole("link").map((a) => [a.textContent, a.getAttribute("href")])).toEqual([["Order #MX8DDT", "/orders/o1"]]);
  });

  it("about requests that wait for somebody senior lead to the list of these", () => {
    const text = "2 requests need somebody senior: not answered or solved in time, or passed on by one of us. The oldest is HELP-6XMF9A.";
    show(<AlertCard alert={alert({ rule: "requests_waiting", title: "Requests wait for somebody senior", text, order_id: null, order_code: null, shop: null, rider: null })} />);
    expect(screen.getByText(text)).toBeTruthy();
    expect(screen.getAllByRole("link").map((a) => [a.textContent, a.getAttribute("href")])).toEqual([["Support", "/support?show=senior"]]);
  });

  it("about a shop or a rider lead to their figures, for those who look after them", async () => {
    const often = alert({ rule: "shop_rejections", title: "A shop turns many orders down", order_id: null, order_code: null });
    show(<AlertCard alert={often} />);
    await waitFor(() => expect(api.me.get).toHaveBeenCalled());
    expect(screen.queryByRole("link", { name: /^About/ })).toBeNull();
    cleanup();
    permissions = ["support:manage", "restaurants:manage", "riders:manage"];
    show(<AlertCard alert={often} />);
    expect((await screen.findByRole("link", { name: "About Jollof Junction" })).getAttribute("href")).toBe("/restaurants/r1");
    expect(screen.getByRole("link", { name: "About Chidi Okafor" }).getAttribute("href")).toBe("/riders/u1");
  });

  it("do not trip over a rule or a priority this page does not know", () => {
    show(<AlertCard alert={{ ...alert(), rule: "from_next_year", priority: "some_day" as never, order_id: null, shop: null, rider: null, notes: undefined as never }} />);
    expect(screen.getByText("Normal")).toBeTruthy();
    expect(screen.queryAllByRole("link")).toEqual([]);
  });
});

describe("an incident", () => {
  it("is opened by the support team, once", async () => {
    show(<OpenAlerts />);
    const opener = await screen.findByRole("button", { name: "Open an incident" });
    opener.focus();
    fireEvent.click(opener);
    const box = within(screen.getByRole("dialog", { name: "Open an incident" }));
    box.getByLabelText("What is wrong?").focus();
    const send = box.getByRole("button", { name: "Tell the team" });
    expect(send).toHaveProperty("disabled", true);
    fireEvent.change(box.getByLabelText("What is wrong?"), { target: { value: "Admiralty Way is flooded" } });
    fireEvent.change(box.getByLabelText("What should the team know or do?"), { target: { value: "Riders can't pass. Expect delays in Lekki." } });
    fireEvent.change(box.getByLabelText("How urgent is it?"), { target: { value: "urgent" } });
    fireEvent.click(send);
    fireEvent.click(send);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(document.activeElement).toBe(opener); // the focus goes back to where it came from
    expect(api.admin.openIncident.mock.calls).toEqual([[{
      title: "Admiralty Way is flooded", description: "Riders can't pass. Expect delays in Lekki.", priority: "urgent", order_id: undefined,
    }]]);
    await waitFor(() => expect(api.admin.alerts).toHaveBeenCalledTimes(2)); // it is in the list
  });

  it("stands on top of the list after that, and the page says that the team sees it", async () => {
    items = Array.from({ length: 8 }, (_, i) => alert({ id: `a${i}`, title: `Alert ${i}` }));
    show(<OpenAlerts />);
    fireEvent.click(await screen.findByRole("button", { name: "Open an incident" }));
    fireEvent.change(screen.getByLabelText("What is wrong?"), { target: { value: " Admiralty Way is flooded " } });
    fireEvent.change(screen.getByLabelText("What should the team know or do?"), { target: { value: "Riders can't pass." } });
    api.admin.openIncident.mockImplementationOnce(async () => {
      const mine = alert({ id: "mine", rule: "incident", title: "Admiralty Way is flooded", priority: "normal" });
      items = [...items, mine]; // the least urgent of all
      return mine;
    });
    fireEvent.click(screen.getByRole("button", { name: "Tell the team" }));
    expect((await screen.findByRole("status")).textContent).toBe("The whole team sees your incident now: Admiralty Way is flooded");
    await waitFor(() => expect(screen.getAllByRole("article").map((a) => a.getAttribute("aria-label"))).toEqual(
      ["Admiralty Way is flooded", "Alert 0", "Alert 1", "Alert 2", "Alert 3", "Alert 4"],
    ));
  });

  it("can be about one order, and stays open when the server says no", async () => {
    const close = vi.fn();
    show(<IncidentDialog order={{ id: "o1", short_code: "MX8DDT" }} onOpened={() => undefined} onClose={close} />);
    expect(screen.getByText("Open an incident about #MX8DDT")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("What is wrong?"), { target: { value: "Shop on fire" } });
    fireEvent.change(screen.getByLabelText("What should the team know or do?"), { target: { value: "Call the customer" } });
    api.admin.openIncident.mockRejectedValueOnce(new ApiError(404, "not_found", "Order not found"));
    fireEvent.click(screen.getByRole("button", { name: "Tell the team" }));
    expect(await screen.findByText("Order not found")).toBeTruthy();
    expect(close).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Tell the team" }));
    await waitFor(() => expect(close).toHaveBeenCalled());
    expect(api.admin.openIncident).toHaveBeenLastCalledWith(expect.objectContaining({ order_id: "o1", priority: "normal" }));
  });

  it("can't be opened by finance, who only looks after the money", async () => {
    permissions = ["payments:read"];
    show(<OpenAlerts />);
    expect(await screen.findByRole("article")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Open an incident" })).toBeNull();
  });
});
