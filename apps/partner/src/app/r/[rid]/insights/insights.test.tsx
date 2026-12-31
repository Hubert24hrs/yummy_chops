import { ApiError, type Analytics } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense, type ComponentProps } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 });

/** A shop's own figures, as the server gave them on 25 December 2026, with some more orders. */
const before: Analytics = {
  period_days: 30, orders_total: 12, orders_completed: 9, gross_sales_kobo: 1_600_000, commission_kobo: 240_000, net_earnings_kobo: 1_360_000,
  average_order_kobo: 1_600_000, acceptance_rate: 0.846, avg_prep_minutes: 18, top_items: [{ name: "Party Jollof Rice", quantity: 2 }],
  series: [{ date: "2026-12-24", orders: 0, gross_kobo: 0 }, { date: "2026-12-25", orders: 1, gross_kobo: 1_600_000 }], forecast_next_7_days_orders: 2,
};
const now: Analytics = {
  ...before,
  orders: {
    received: 13, accepted: 11, rejected: 1, unanswered: 1, called_off: 2, cancelled_by_customers: 3, sold_out: 4, late: 5, completed: 9, wrong: 6, not_counted: 7,
  },
  accept_minutes: 0.4, prep_minutes: 21.5, keeping_rate: 0.818, late_rate: null, late_tolerance_minutes: 5, correct_rate: 0,
  reasons: [{ text: "We have no more of it", count: 2 }], complaints: { missing_item: 3, substitution: 2, packaging_leaked: 1 }, rating: 4.7, rating_count: 1241,
  reviews: [{ stars: 4, comment: "Hot and tasty", at: "2026-12-25T17:45:56.480816Z" }, { stars: 1, comment: null, at: "2026-12-24T09:05:00Z" }],
};
const api = { partner: { analytics: vi.fn(async (_rid: string, _days: number) => now) } };
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("next/link", () => ({ default: (props: ComponentProps<"a">) => <a {...props} /> }));

const { default: InsightsPage } = await import("./page");
const known = <T,>(value: T) => Object.assign(Promise.resolve(value), { status: "fulfilled", value });
const show = () => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <Suspense fallback={<p>Loading</p>}><InsightsPage params={known({ rid: "r-main" })} /></Suspense>
  </QueryClientProvider>,
);
/** A figure with its line of explanation, as one text. */
const card = async (label: string) => (await screen.findByText(label)).parentElement!.textContent;

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("a shop's figures", () => {
  it("says what each of them means, and that there is no data yet where there is none", async () => {
    show();
    expect(await card("Orders you took")).toBe("Orders you took85%Of the orders that you said yes or no to. Not answering in time counts as no.");
    expect(await card("Orders you kept")).toBe("Orders you kept82%Of the orders you took: the ones that were not called off later because of something on your side.");
    expect(await card("Late orders")).toBe("Late ordersNo data yetOf the orders you got ready. Ready more than 5 minutes after the time you said first.");
    expect(await card("Orders without a mistake")).toMatch(/^Orders without a mistake0%/); // nothing right is not "no data"
    expect(await card("Time to answer")).toMatch(/^Time to answerUnder 1 min/);
    expect(await card("Time to get ready")).toMatch(/^Time to get ready22 min/);
    expect(await card("Your earnings")).toBe("Your earnings₦13,600after ₦2,400 commission and the refunds that you paid"); // as the server works it out
    expect(document.body.textContent).not.toMatch(/score/i); // that is for our team
  });

  it("says what our team calls late", async () => {
    api.partner.analytics.mockResolvedValueOnce({ ...now, late_tolerance_minutes: 1 });
    show();
    expect(await card("Late orders")).toMatch(/Ready more than 1 minute after the time you said first\.$/);
    expect(await card("Late")).toMatch(/^LateReady more than 1 minute after/);
    cleanup();
    api.partner.analytics.mockResolvedValueOnce({ ...now, late_tolerance_minutes: 0 });
    show();
    expect(await card("Late orders")).toMatch(/Ready after the time you said first\.$/);
  });

  it("counts what became of the orders", async () => {
    show();
    const list = within(await screen.findByRole("region", { name: "How your orders went" })).getAllByRole("definition").map((dd) => {
      const label = dd.previousElementSibling!.firstElementChild!.textContent;
      expect(dd.previousElementSibling!.lastElementChild!.textContent).toMatch(/\.$/); // a line of explanation each
      return [label, Number(dd.textContent)];
    });
    expect(list).toEqual([
      ["Orders that reached you", 13], ["Taken", 11], ["Turned down", 1], ["Not answered", 1], ["Called off after you took them", 2], ["Cancelled by customers", 3],
      ["Something was sold out", 4], ["Late", 5], ["Finished", 9], ["Something missing or wrong", 6], ["Left out", 7],
    ]);
  });

  it("shows the reasons, the complaints and the latest reviews", async () => {
    show();
    expect((await screen.findByText("We have no more of it")).parentElement!.textContent).toBe("We have no more of it2");
    expect(screen.getByText("Something is missing").parentElement!.textContent).toBe("Something is missing3");
    expect(screen.getByText("Something was replaced without asking me")).toBeTruthy(); // the words of the Complaints page, which come from the server
    expect(screen.getByText("packaging leaked")).toBeTruthy(); // a kind that this page does not know yet
    expect(screen.getByRole("link", { name: "See the complaints" }).getAttribute("href")).toBe("/r/r-main/complaints");
    expect(screen.getByText("4.7 of 5 stars, from 1241 ratings in all")).toBeTruthy();
    expect(screen.getByText("Hot and tasty").parentElement!.textContent).toBe("★★★★☆4 of 5 stars25 Dec, 6:45 PMHot and tasty");
  });

  it("asks for 7, 30 or 90 days, and can try again", async () => {
    api.partner.analytics.mockRejectedValueOnce(new ApiError(403, "forbidden", "You don't have access to this"));
    show();
    expect(await screen.findByText("You don't have access to this")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await screen.findByText("Orders you took");
    const period = screen.getByRole("combobox", { name: "Period" }) as HTMLSelectElement;
    expect([...period.options].map((o) => o.text)).toEqual(["Last 7 days", "Last 30 days", "Last 90 days"]);
    fireEvent.change(period, { target: { value: "90" } });
    await waitFor(() => expect(api.partner.analytics).toHaveBeenLastCalledWith("r-main", 90));
    await screen.findByText("Orders you took");
  });

  it("starts the chart at the newest day, for every period", async () => {
    const width = vi.spyOn(Element.prototype, "scrollWidth", "get").mockReturnValue(1260); // jsdom measures nothing
    show();
    const chart = () => screen.findByRole("group", { name: "Daily sales, day by day" });
    expect((await chart()).scrollLeft).toBe(1260);
    const choose = (days: string) => fireEvent.change(screen.getByRole("combobox", { name: "Period" }), { target: { value: days } });
    choose("90");
    await waitFor(() => expect(api.partner.analytics).toHaveBeenLastCalledWith("r-main", 90));
    (await chart()).scrollLeft = 0; // somebody looks at the first days
    choose("30"); // it is known already, so the page does not load
    expect((await chart()).scrollLeft).toBe(1260);
    width.mockRestore();
  });

  it("shows what a server from before tells, and leaves out the rest", async () => {
    api.partner.analytics.mockResolvedValueOnce(before);
    show();
    expect(await card("Orders you took")).toMatch(/85%/);
    for (const missing of ["Orders you kept", "Time to answer", "Turned down", "Latest reviews", "What customers complained about"]) expect(screen.queryByText(missing)).toBeNull();
    expect(screen.getByText("Party Jollof Rice")).toBeTruthy();
  });

  it("has something to say to a shop that has just started", async () => {
    const none = Object.fromEntries(Object.keys(now.orders!).map((k) => [k, 0])) as unknown as Analytics["orders"];
    api.partner.analytics.mockResolvedValueOnce({
      ...now, top_items: [], acceptance_rate: null, orders: none, keeping_rate: null, correct_rate: null, accept_minutes: null, prep_minutes: null,
      reasons: [], complaints: {}, rating: 0, rating_count: 0, reviews: [],
    });
    show();
    expect(await screen.findAllByText("No data yet")).toHaveLength(6);
    for (const text of ["No orders turned down or called off.", "No complaints.", "Nobody has rated you yet."]) expect(screen.getByText(text)).toBeTruthy();
  });
});
