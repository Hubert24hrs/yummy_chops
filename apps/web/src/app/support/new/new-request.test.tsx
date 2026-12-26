import { ApiError, type MyTicket, type NewTicket, type Order } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ComponentProps } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 });

const line = (name: string, quantity: number, selection_labels: string[] = []) => ({ item_id: name, name, quantity, selection_labels, line_total_kobo: 0 });
const order = (over: object = {}) => ({
  id: "o1", short_code: "6YXXN3", status: "completed", vertical: "food", fulfillment: "delivery", restaurant_name: "Jollof Junction", created_at: "2025-12-25T12:00:00Z",
  progress: { step: 5, total_steps: 5, label: "Completed" }, rider: { name: "Musa Test", phone: null, vehicle: null }, actions: { report_problem: true, not_received: true },
  lines: [line("Party Jollof Rice", 3, ["Size: Large"]), line("Chapman", 1)], ...over,
}) as unknown as Order;
const opened: MyTicket = {
  id: "t1", reference: "HELP-6XMF9A", order_id: "o1", category: "missing_item", category_label: "Something is missing", description: "", status: "open", resolution: null,
  created_at: "2025-12-25T17:45:53Z", updated_at: "2025-12-25T17:45:53Z", answer_text: "We aim to answer within 24 hours.",
};
let query = "";
const api = {
  orders: {
    get: vi.fn(async (_id: string) => order()), list: vi.fn(async (_limit: number): Promise<Order[]> => [order(), order({ id: "o2", short_code: "SECOND" })]),
    dispute: vi.fn(async (_id: string, _why: string) => order({ status: "disputed" })),
  },
  support: {
    open: vi.fn(async (_body: NewTicket) => opened), mine: vi.fn(async (_role: string): Promise<MyTicket[]> => []),
    addPhoto: vi.fn(async (_id: string, _data: string) => opened),
  },
};
const smaller = vi.fn(async (photo: File) => `data:image/jpeg;base64,${photo.name}`);
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: { uid: "u1" } }) }));
vi.mock("@/lib/photo", () => ({ smallerPhoto: (photo: File) => smaller(photo) }));
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(query), useRouter: () => ({ push: vi.fn() }) }));
vi.mock("next/link", () => ({ default: (props: ComponentProps<"a">) => <a {...props} /> }));

const { default: NewRequestPage } = await import("./page");
function show(address: string) {
  query = address;
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><NewRequestPage /></QueryClientProvider>);
  return qc;
}
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const question = (name: string) => screen.findByRole("heading", { level: 2, name });
const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const photo = (name: string) => new File(["x"], name, { type: "image/jpeg" });
const addPhotos = (...files: File[]) => fireEvent.change(screen.getByLabelText("Add a photo"), { target: { files } });

beforeEach(() => { window.history.replaceState(null, "", "/support/new"); });
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("Report a problem, from the order", () => {
  it("something is missing: which things and how many, a photo, some words, and then its number", async () => {
    show("order=o1");
    expect(await screen.findByRole("heading", { level: 1, name: "Report a problem" })).toBeTruthy();
    expect(screen.getByText("Jollof Junction · #6YXXN3")).toBeTruthy();
    expect(screen.getByRole("heading", { level: 2, name: "What is wrong?" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Back" })).toBeNull(); // the first step
    press("Something is missing");

    expect(document.activeElement).toBe(await question("What is missing?")); // read out, and at its top
    expect(screen.getByText("Step 2 of 4")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Add one Party Jollof Rice" })).toBeNull();
    fireEvent.click(screen.getByRole("checkbox", { name: /3 × Party Jollof Rice/ }));
    press("Remove one Party Jollof Rice"); // of the three, two are missing
    expect(screen.queryByRole("button", { name: "Add one Chapman" })).toBeNull(); // there was only one
    press("Next");

    await question("Do you have a photo?");
    addPhotos(photo("bag"));
    expect((await screen.findByRole("img", { name: "Photo 1" })).getAttribute("src")).toBe("data:image/jpeg;base64,bag");
    press("Next");

    await question("What happened?");
    expect(screen.getByText("You can leave it empty")).toBeTruthy(); // the things say it already
    type("In a few words", "Only one was in the bag");
    const send = screen.getByRole("button", { name: "Send" });
    fireEvent.click(send);
    fireEvent.click(send);
    const sent = await screen.findByRole("heading", { level: 1, name: "Sent. Your number is HELP-6XMF9A" });
    expect(document.activeElement).toBe(sent);
    expect(screen.getByText("We aim to answer within 24 hours.")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Open your request" }).getAttribute("href")).toBe("/support/t1");
    expect(screen.getByRole("link", { name: "Back to your order" }).getAttribute("href")).toBe("/orders/o1");
    expect(api.support.open.mock.calls).toEqual([[{
      role: "customer", category: "missing_item", order_id: "o1", description: "Only one was in the bag", lines: [{ line: 0, quantity: 2 }], payment_reference: undefined,
    }]]);
    await waitFor(() => expect(screen.getByRole("status").textContent).toBe("Your photo is with it."));
    expect(api.support.addPhoto.mock.calls).toEqual([["t1", "data:image/jpeg;base64,bag"]]);
  });

  it("the wrong food, without a word more: the things say what it is about", async () => {
    show("order=o1");
    fireEvent.click(await screen.findByRole("button", { name: "I got the wrong thing" }));
    await question("Which things are wrong?");
    fireEvent.click(screen.getByRole("checkbox", { name: /1 × Chapman/ }));
    press("Next");
    await question("Do you have a photo?");
    press("Next");
    await question("What happened?");
    press("Send");
    expect(await screen.findByRole("heading", { level: 1, name: "Sent. Your number is HELP-6XMF9A" })).toBeTruthy();
    expect(api.support.open).toHaveBeenCalledWith(expect.objectContaining({ category: "wrong_order", order_id: "o1", lines: [{ line: 1, quantity: 1 }], description: "" }));
    expect(api.support.addPhoto).not.toHaveBeenCalled();
    expect(screen.queryByText(/photo/)).toBeNull();
  });

  it("the way back keeps what was filled in, and another problem asks its own questions", async () => {
    show("order=o1");
    fireEvent.click(await screen.findByRole("button", { name: "Bad or spoiled food" }));
    await question("What was not good?");
    fireEvent.click(screen.getByRole("checkbox", { name: /1 × Chapman/ }));
    press("Next");
    await question("Do you have a photo?");
    press("Next");
    await question("What happened?");
    type("In a few words", "It was sour");
    press("Back");
    press("Back");
    expect(screen.getByRole<HTMLInputElement>("checkbox", { name: /1 × Chapman/ }).checked).toBe(true);
    press("Back");
    expect(screen.getByRole("button", { name: "Bad or spoiled food" }).getAttribute("aria-pressed")).toBe("true");
    press("It came late"); // not about things
    await question("Do you have a photo?");
    expect(screen.getByText("Step 2 of 3")).toBeTruthy();
    press("Next");
    await question("What happened?");
    expect(screen.getByLabelText<HTMLTextAreaElement>("In a few words").value).toBe("It was sour");
    press("Send");
    await screen.findByRole("heading", { level: 1, name: /^Sent/ });
    expect(api.support.open).toHaveBeenCalledWith(expect.objectContaining({ category: "late_delivery", lines: undefined }));
  });

  it("without things some words are needed; what the server refuses is said in its words, and can be sent again", async () => {
    show("order=o1");
    fireEvent.click(await screen.findByRole("button", { name: "About the rider" }));
    await question("Do you have a photo?");
    press("Next");
    await question("What happened?");
    press("Send");
    expect(screen.getByRole("alert").textContent).toBe("Tell us in a few words what happened");
    expect(api.support.open).not.toHaveBeenCalled();
    api.support.open.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops. Check your connection and try again."));
    type("In a few words", "He went to the wrong gate");
    press("Send");
    expect((await screen.findByRole("alert")).textContent).toMatch(/^We couldn't reach Yummy Chops/);
    press("Send");
    expect(await screen.findByRole("heading", { level: 1, name: /^Sent/ })).toBeTruthy();
  });

  it("says so when the order can't be read, and tries again", async () => {
    api.orders.get.mockRejectedValueOnce(new ApiError(404, "not_found", "Order not found"));
    show("order=o1");
    expect(await screen.findByText("Order not found")).toBeTruthy();
    press("Try again");
    expect(await question("What is wrong?")).toBeTruthy();
  });
});

describe("the photos of a request", () => {
  it("one that fails is sent again by itself, and the request is safe", async () => {
    show("order=o1");
    fireEvent.click(await screen.findByRole("button", { name: "Something else" }));
    await question("Do you have a photo?");
    addPhotos(photo("one"), photo("two"), photo("three"));
    await screen.findByRole("img", { name: "Photo 3" });
    press("Next");
    await question("What happened?");
    type("In a few words", "Please look at the photos");
    api.support.addPhoto.mockImplementation(async (_id, data) => {
      if (data.endsWith("two") && api.support.addPhoto.mock.calls.length < 4) throw new ApiError(0, "network_error", "We couldn't reach Yummy Chops.");
      return opened;
    });
    press("Send");
    const problem = await screen.findByRole("alert");
    expect(screen.getByRole("heading", { level: 1, name: "Sent. Your number is HELP-6XMF9A" })).toBeTruthy();
    expect(problem.textContent).toContain("1 photo was not sent. Your request itself is with us.");
    expect(problem.textContent).toContain("We couldn't reach Yummy Chops.");
    const again = screen.getByRole("button", { name: "Try again" });
    fireEvent.click(again);
    fireEvent.click(again);
    await waitFor(() => expect(screen.getByRole("status").textContent).toBe("Your 3 photos are with it."));
    expect(api.support.addPhoto.mock.calls.map(([, data]) => data.split(",")[1])).toEqual(["one", "two", "three", "two"]);
    expect(api.support.open).toHaveBeenCalledTimes(1);
  });

  it("can be taken out again, are at most four, and one that can't be opened is said", async () => {
    show("order=o1");
    fireEvent.click(await screen.findByRole("button", { name: "Something else" }));
    await question("Do you have a photo?");
    smaller.mockRejectedValueOnce(new Error("We can't open this photo. Choose another one, or take a new one."));
    addPhotos(photo("broken"));
    expect((await screen.findByRole("alert")).textContent).toMatch(/^We can't open this photo/);
    addPhotos(photo("1"), photo("2"), photo("3"), photo("4"), photo("5"));
    await screen.findByRole("img", { name: "Photo 4" });
    await waitFor(() => expect(smaller).toHaveBeenCalledTimes(6));
    expect(screen.queryByRole("img", { name: "Photo 5" })).toBeNull();
    expect(screen.queryByLabelText("Add a photo")).toBeNull(); // there is no room for more
    press("Remove photo 2");
    expect(within(screen.getByRole("list", { name: "Your photos" })).getAllByRole("img").map((i) => i.getAttribute("src")!.split(",")[1])).toEqual(["1", "3", "4"]);
    expect(await screen.findByLabelText("Add a photo")).toBeTruthy();
  });
});

describe("an order that never came", () => {
  const review: MyTicket = { ...opened, id: "t7", reference: "HELP-NEVER1", category: "not_received" };

  async function tell() {
    fireEvent.click(await screen.findByRole("button", { name: "I did not receive it" }));
    await question("Do you have a photo?");
    addPhotos(photo("door"));
    await screen.findByRole("img", { name: "Photo 1" });
    press("Next");
    await question("What happened?");
    expect(screen.getByText(/^Please ask around first/)).toBeTruthy();
    type("In a few words", "Nobody called and nothing came");
    press("Send");
  }

  it("goes under review, and the photos go to the request that the server opens for it", async () => {
    // An older one about the same order that we solved, and one about another order: neither is it.
    const others = [{ ...review, id: "t0", status: "resolved" as const }, { ...review, id: "t9", order_id: "o9" }];
    api.support.mine.mockResolvedValueOnce(others).mockResolvedValueOnce([review, ...others]);
    const qc = show("order=o1");
    await tell();
    expect(await screen.findByRole("heading", { level: 1, name: "Sent. Your number is HELP-NEVER1" })).toBeTruthy();
    expect(api.orders.dispute.mock.calls).toEqual([["o1", "Nobody called and nothing came"]]);
    expect(api.support.open).not.toHaveBeenCalled(); // that would leave the order as it is
    expect(qc.getQueryData<Order>(["order", "o1"])!.status).toBe("disputed");
    await waitFor(() => expect(api.support.addPhoto).toHaveBeenCalledWith("t7", "data:image/jpeg;base64,door"));
  });

  it("says where to find it when the server takes longer to open it", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      show("order=o1");
      await tell();
      await act(() => vi.advanceTimersByTimeAsync(5_000));
      expect(await screen.findByRole("heading", { level: 1, name: "Sent to our team" })).toBeTruthy();
      expect(screen.getByText("You find it under Support in a moment. Please add your photos there.")).toBeTruthy();
      expect(screen.getByRole("link", { name: "Go to Support" }).getAttribute("href")).toBe("/support");
      expect(api.support.addPhoto).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });

  it("is only there while the server allows it, and its refusal is said", async () => {
    api.orders.get.mockResolvedValueOnce(order({ actions: { report_problem: true, not_received: false } }));
    show("order=o1");
    await screen.findByRole("button", { name: "It came late" });
    expect(screen.queryByRole("button", { name: "I did not receive it" })).toBeNull();
    cleanup();
    api.orders.dispute.mockRejectedValueOnce(new ApiError(409, "invalid_transition", "Disputes must be raised within 48 hours of delivery"));
    show("order=o1");
    await tell();
    expect((await screen.findByRole("alert")).textContent).toBe("Disputes must be raised within 48 hours of delivery");
  });
});

describe("Ask our team, without an order", () => {
  it("a payment that we are checking comes with its reference", async () => {
    show("payment=YC-ABC123");
    expect(await screen.findByRole("heading", { level: 1, name: "Ask our team" })).toBeTruthy();
    expect(screen.getByText("Payment or refund")).toBeTruthy();
    expect(api.orders.list).not.toHaveBeenCalled();
    press("Next");
    await question("What happened?");
    expect(screen.getByLabelText<HTMLInputElement>("Payment reference (optional)").value).toBe("YC-ABC123");
    type("In a few words", "The money left my account");
    api.support.open.mockRejectedValueOnce(new ApiError(404, "not_found", "We can't find that payment on your account"));
    press("Send");
    expect((await screen.findByRole("alert")).textContent).toBe("We can't find that payment on your account");
    type("Payment reference (optional)", " ");
    press("Send");
    expect(await screen.findByRole("heading", { level: 1, name: /^Sent/ })).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Back to your order" })).toBeNull();
    expect(api.support.open.mock.calls.map(([body]) => body.payment_reference)).toEqual(["YC-ABC123", undefined]);
    expect(api.support.open.mock.calls[0]![0]).toMatchObject({ role: "customer", category: "payment", order_id: undefined, description: "The money left my account" });
  });

  it("asks which order it is about, and has the problems that fit it", async () => {
    show("");
    const list = await question("Which order is it about?");
    fireEvent.click(await within(list.closest("section")!).findByRole("button", { name: /#SECOND/ }));
    await question("What is wrong?");
    expect(screen.getByText("Jollof Junction · #SECOND")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Something is missing" })).toBeTruthy();
    press("Back");
    press("It is not about an order");
    await question("What is it about?");
    expect(screen.queryByRole("button", { name: "Something is missing" })).toBeNull(); // that needs an order
    press("My account");
    await question("Do you have a photo?");
    press("Next");
    await question("What happened?");
    expect(screen.queryByLabelText(/Payment reference/)).toBeNull();
    type("In a few words", "I have two accounts");
    press("Send");
    await screen.findByRole("heading", { level: 1, name: /^Sent/ });
    expect(api.support.open).toHaveBeenCalledWith(expect.objectContaining({ category: "account", order_id: undefined }));
  });

  it("nobody without orders is asked for one", async () => {
    api.orders.list.mockResolvedValueOnce([]);
    show("");
    expect(await question("What is it about?")).toBeTruthy();
    expect(screen.queryByText("Which order is it about?")).toBeNull();
  });

  it("can be asked also when the orders can't be read", async () => {
    api.orders.list.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    show("");
    expect(await screen.findByText("We couldn't reach Yummy Chops.")).toBeTruthy();
    press("It is not about an order");
    expect(await question("What is it about?")).toBeTruthy();
  });
});
