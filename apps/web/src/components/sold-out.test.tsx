import { ApiError, type Order, type OrderChange } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = { orders: { get: vi.fn(async (_id: string): Promise<object> => order), answerChange: vi.fn() } };
vi.mock("@/lib/api", () => ({ useApi: () => api }));
const { SoldOutLines, SoldOutQuestions } = await import("./sold-out");

/** As the server sends it (docs/adr/0046): two of the drink are sold out, and the shop offers something else. */
const chapman = {
  id: "till-3-0001", item_id: "drink", name: "Chapman", options: [], quantity: 2, allergies: ["egg"], note: "The Chapman mix is finished", state: "waiting",
  asked_at: "2026-12-25T16:55:38Z", answer_by: "2026-12-25T17:03:38Z", answered_at: null, answered_by: null, refund_kobo: 0,
  replacement: { item_id: "moimoi", name: "Moi Moi", quantity: 2, line_total_kobo: 300_000, selection_labels: ["Size: Large"] },
  text: "2 × Chapman is sold out at Jollof Junction. They offer 2 × Moi Moi instead.",
  choices: [{ answer: "accept", refund_kobo: 210_750 }, { answer: "remove", refund_kobo: 526_875 }, { answer: "cancel_order", refund_kobo: 1_772_000 }],
};
const malt = {
  ...chapman, id: "till-3-0002", item_id: "malt", name: "Malt drink", quantity: 1, allergies: [], note: null, replacement: null,
  text: "Malt drink is sold out at Jollof Junction.", choices: [{ answer: "remove", refund_kobo: 105_375 }, { answer: "cancel_order", refund_kobo: 1_772_000 }],
};
const taken = { ...chapman, state: "accepted", answered_by: "customer", refund_kobo: 210_750, choices: [],
  text: "You chose 2 × Moi Moi instead of 2 × Chapman. ₦2,107.50 goes back to you." };
const removed = { ...chapman, state: "removed", answered_by: "customer", refund_kobo: 526_875, choices: [],
  text: "2 × Chapman was sold out and is off your order. ₦5,268.75 goes back to you." };

let order: object;
/** What the server answers to everything from now on. */
const decided = (changes: object[], over: object = {}) => async () => (order = { ...order, changes, ...over });

function Page() {
  const { data } = useQuery({ queryKey: ["order", "o1"], queryFn: () => api.orders.get("o1") });
  return data ? <><SoldOutQuestions order={data as Order} /><SoldOutLines order={data as Order} /></> : null;
}
async function show(...changes: object[]) {
  order = { id: "o1", short_code: "UUNMSZ", restaurant_name: "Jollof Junction", status: "restaurant_accepted", cancellation: null, changes };
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  qc.setQueryData(["order", "o1"], order);
  await act(async () => { render(<QueryClientProvider client={qc}><Page /></QueryClientProvider>); });
  /** The next look at the order, as the page does by itself every few seconds. */
  return { lookAgain: () => act(() => qc.refetchQueries({ queryKey: ["order", "o1"] })) };
}
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const noButton = (name: string | RegExp) => expect(screen.queryByRole("button", { name })).toBeNull();
const pressTwice = (el: HTMLElement) => act(() => { el.click(); el.click(); });
const news = () => within(screen.getByRole("status")).queryAllByText(/./).map((p) => p.textContent);
const lines = () => within(screen.getByRole("list", { name: "Changes to your order" })).getAllByRole("listitem").map((li) => li.textContent);
const at = (time: string) => vi.setSystemTime(new Date(`2026-12-25T${time}Z`));

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-25T16:56:00Z") });
  api.orders.get.mockImplementation(async () => order);
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.resetAllMocks();
});

describe("something of the order is sold out", () => {
  it("asks in the server's words, with what the shop says, what it may contain, the time and what comes back", async () => {
    await show(chapman);
    expect(screen.getByRole("heading", { name: "Please choose" })).toBeTruthy();
    expect(screen.getByText(chapman.text)).toBeTruthy();
    expect(screen.getByText("Moi Moi: Size: Large")).toBeTruthy();
    expect(screen.getByText("The shop says: The Chapman mix is finished")).toBeTruthy();
    expect(screen.getByText("Contains or may contain: egg").parentElement!.className).toContain("text-danger");
    expect(screen.getByText(/^Please choose until/).textContent).toBe("Please choose until 6:03 PM · 8 minutes left");
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual([
      "Take the Moi Moi₦2,107.50 back", "Leave it out₦5,268.75 back", "Cancel the order₦17,720 back"]);
    expect(screen.queryByText("It is the only thing left in your order.")).toBeNull();
    expect(screen.queryByRole("list", { name: "Changes to your order" })).toBeNull(); // nothing is decided
    expect(api.orders.answerChange).not.toHaveBeenCalled(); // nothing is taken without a yes
  });

  it("takes what the shop offers only after a yes, once for two quick presses, and says what became of it", async () => {
    await show(chapman);
    api.orders.answerChange.mockImplementation(decided([taken]));
    pressTwice(button(/Take the Moi Moi/));
    await waitFor(() => expect(news()).toContain(taken.text));
    expect(api.orders.answerChange.mock.calls).toEqual([["o1", "till-3-0001", "accept"]]);
    noButton(/./);
    expect(lines()).toEqual([taken.text]); // and it stays under the things of the order
  });

  it("a refused replacement is left out: nothing else comes in its place", async () => {
    await show(chapman);
    api.orders.answerChange.mockImplementation(decided([removed]));
    fireEvent.click(button(/Leave it out/));
    await waitFor(() => expect(news()).toContain(removed.text));
    expect(api.orders.answerChange.mock.calls).toEqual([["o1", "till-3-0001", "remove"]]);
  });

  it("asks once more before the whole order is cancelled", async () => {
    await show(chapman);
    fireEvent.click(button(/Cancel the order/));
    const sheet = within(screen.getByRole("dialog", { name: "Cancel the whole order?" }));
    expect(sheet.getByText(/Everything in order #UUNMSZ will be cancelled/).textContent).toBe(
      "Everything in order #UUNMSZ will be cancelled, and ₦17,720 is paid back. This cannot be undone.");
    fireEvent.click(sheet.getByRole("button", { name: "Go back" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(document.body); // nothing was focused before, so nothing gets the focus back
    expect(api.orders.answerChange).not.toHaveBeenCalled();

    const text = "You cancelled this order because Chapman was sold out.";
    api.orders.answerChange.mockImplementation(decided(
      [{ ...chapman, state: "order_cancelled", choices: [], text: "Chapman was sold out, and the order was cancelled." }],
      { status: "refund_pending", cancellation: { by: "customer", text } }));
    fireEvent.click(button(/Cancel the order/));
    pressTwice(button("Yes, cancel the order"));
    await waitFor(() => noButton(/./));
    expect(api.orders.answerChange.mock.calls).toEqual([["o1", "till-3-0001", "cancel_order"]]);
    expect(news()).toEqual([]); // the page says why the order was cancelled
    expect(lines()).toEqual(["Chapman was sold out, and the order was cancelled."]);
  });

  it("the only thing in the order can't be left out", async () => {
    await show({ ...chapman, replacement: null, allergies: [], note: null, text: "Chapman is sold out at Jollof Junction.", choices: [{ answer: "cancel_order", refund_kobo: 381_688 }] });
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["Cancel the order₦3,816.88 back"]);
    expect(screen.getByText("It is the only thing left in your order.")).toBeTruthy();
    expect(screen.queryByText(/The shop says|Contains/)).toBeNull();
  });

  it("two things are two questions, and answering one leaves the other open", async () => {
    await show(chapman, malt);
    const [first, second] = screen.getAllByRole("region", { name: "Please choose" });
    expect(within(first!).getByText(chapman.text)).toBeTruthy();
    let answer!: (order: object) => void;
    api.orders.answerChange.mockReturnValue(new Promise((r) => { answer = r; }));
    fireEvent.click(within(second!).getByRole("button", { name: /Leave it out/ }));
    await waitFor(() => expect(within(second!).getByRole("button", { name: /Leave it out/ }).getAttribute("aria-busy")).toBe("true"));
    expect(screen.getAllByRole<HTMLButtonElement>("button").every((b) => b.disabled)).toBe(true); // one answer at a time
    order = { ...order, changes: [chapman, { ...malt, state: "removed", text: "Malt drink was sold out and is off your order.", choices: [] }] };
    await act(async () => answer(order));
    await waitFor(() => expect(news()).toContain("Malt drink was sold out and is off your order."));
    expect(api.orders.answerChange.mock.calls).toEqual([["o1", "till-3-0002", "remove"]]);
    expect(screen.getAllByRole("region", { name: "Please choose" })).toHaveLength(1);
    expect(button(/Take the Moi Moi/).hasAttribute("disabled")).toBe(false);
  });
});

describe("the time to answer", () => {
  it("counts the minutes down", async () => {
    vi.useFakeTimers({ toFake: ["Date", "setInterval", "clearInterval"], now: new Date("2026-12-25T17:01:30Z") });
    await show(malt);
    expect(screen.getByText(/^Please choose until/).textContent).toBe("Please choose until 6:03 PM · 3 minutes left");
    act(() => { vi.advanceTimersByTime(90_000); });
    expect(screen.getByText(/^Please choose until/).textContent).toBe("Please choose until 6:03 PM · 1 minute left");
  });

  it("a device with a wrong clock can answer all the same: only the server knows when it is over", async () => {
    at("19:40:00"); // hours ahead
    const { lookAgain } = await show(chapman);
    const until = () => screen.getByText(/^Please choose until/).textContent;
    expect(until()).toBe("Please choose until 6:03 PM");
    expect(screen.getAllByRole<HTMLButtonElement>("button").some((b) => b.disabled)).toBe(false);
    await lookAgain();
    expect(api.orders.answerChange).not.toHaveBeenCalled(); // and nothing is decided for the customer here
    api.orders.answerChange.mockImplementation(decided([taken]));
    fireEvent.click(button(/Take the Moi Moi/));
    await waitFor(() => expect(news()).toContain(taken.text));

    cleanup();
    at("14:00:00"); // hours behind: more time than anybody ever has
    await show(chapman);
    expect(until()).toBe("Please choose until 6:03 PM");
  });
});

describe("when the answer does not count", () => {
  it("it was decided already: says so, reads the order again and says what became of it", async () => {
    await show(chapman);
    const late = { ...removed, answered_by: "system", text: "2 × Chapman was sold out and is off your order. We had no answer in time. ₦5,268.75 goes back to you." };
    api.orders.answerChange.mockImplementation(async () => {
      order = { ...order, changes: [late] };
      throw new ApiError(409, "already_decided", "This is decided already: Chapman is left out", { state: "removed" });
    });
    let read!: () => void;
    api.orders.get.mockImplementation(() => new Promise((r) => { read = () => r(order); }));
    fireEvent.click(button(/Take the Moi Moi/));
    expect(await screen.findByText("This is decided already: Chapman is left out")).toBeTruthy();
    await act(async () => read());
    await waitFor(() => expect(news()).toContain(late.text));
    noButton(/./);
    expect(screen.queryByText("This is decided already: Chapman is left out")).toBeNull();
  });

  it("a question that somebody else answered goes away and says what became of it", async () => {
    const { lookAgain } = await show(chapman);
    order = { ...order, changes: [{ ...chapman, state: "withdrawn", answered_by: "shop", choices: [], text: "Jollof Junction has 2 × Chapman after all." }] };
    await lookAgain();
    await waitFor(() => expect(news()).toContain("Jollof Junction has 2 × Chapman after all."));
    noButton(/./);
  });

  it("without a connection, or when what the shop offers is gone too, the question stays and says why", async () => {
    await show(chapman);
    api.orders.answerChange.mockRejectedValueOnce(new ApiError(409, "item_unavailable", "Moi Moi is sold out now too. Please choose something else"));
    fireEvent.click(button(/Take the Moi Moi/));
    expect(await screen.findByText("Moi Moi is sold out now too. Please choose something else")).toBeTruthy();
    await waitFor(() => expect(button(/Leave it out/).hasAttribute("disabled")).toBe(false));
    expect(news()).toEqual([]);
  });
});

describe("an answer from before, or from later", () => {
  it("shows nothing when there is nothing about sold-out things", async () => {
    await show();
    expect(document.body.textContent).toBe("");
    cleanup();
    const old = { id: "o1" } as Order;
    render(<QueryClientProvider client={new QueryClient()}><SoldOutQuestions order={old} /><SoldOutLines order={old} /></QueryClientProvider>);
    expect(document.body.textContent).toBe("");
  });

  it("has no button for an answer that this page does not know, and none when the server offers none", async () => {
    await show({ ...chapman, choices: [{ answer: "phone_me", refund_kobo: 0 }, { answer: "remove", refund_kobo: 0 }] }, { ...malt, choices: undefined, allergies: undefined } as Partial<OrderChange>);
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["Leave it out"]); // and no "₦0 back"
    expect(screen.getByText(malt.text)).toBeTruthy();
  });

  it("news from before the page was opened is only under the things of the order", async () => {
    await show(removed);
    expect(screen.queryByRole("status")).toBeNull();
    expect(lines()).toEqual([removed.text]);
  });
});
