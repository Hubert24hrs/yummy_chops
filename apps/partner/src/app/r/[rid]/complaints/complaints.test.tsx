import { ApiError, type Complaint } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense, type ComponentProps } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 });

const complaint = (over: Partial<Complaint> = {}): Complaint => ({
  id: "t-1", reference: "HELP-6XMF9A", order_id: "o-1", order_code: "6YXXN3", category: "missing_item", category_label: "Something is missing",
  lines: [{ line: 0, name: "Party Jollof Rice", quantity: 1 }], text: "The drink was not in the bag. Please call (number hidden).", status: "open",
  created_at: "2025-12-25T17:45:53.941900Z", shop_response: null, can_reply: true, ...over,
});
const answered = { at: "2025-12-25T18:05:00Z", by_name: null, text: "Sorry, it was left on the counter." };
const api = {
  partner: {
    complaints: vi.fn(async (_rid: string): Promise<Complaint[]> => [complaint()]),
    replyToComplaint: vi.fn(async (_rid: string, id: string, text: string) => complaint({ id, shop_response: { ...answered, text } })),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("next/link", () => ({ default: (props: ComponentProps<"a">) => <a {...props} /> }));

const { default: ComplaintsPage } = await import("./page");
const known = <T,>(value: T) => Object.assign(Promise.resolve(value), { status: "fulfilled", value });
function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <Suspense fallback={<p>Loading</p>}><ComplaintsPage params={known({ rid: "r-main" })} /></Suspense>
    </QueryClientProvider>,
  );
  return qc;
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("complaints", () => {
  it("shows what the customer reported, and sends our team what happened, once", async () => {
    show();
    const card = within(await screen.findByRole("article", { name: "Something is missing, order 6YXXN3" }));
    expect(card.getByText("25 Dec, 6:45 PM · HELP-6XMF9A")).toBeTruthy();
    expect(card.getByText("1× Party Jollof Rice")).toBeTruthy();
    expect(card.getByText("The drink was not in the bag. Please call (number hidden).")).toBeTruthy();
    expect(card.getByRole("link", { name: "See order 6YXXN3" }).getAttribute("href")).toBe("/r/r-main/orders?order=o-1");
    expect(card.getByText("Waits for your answer")).toBeTruthy();
    expect(card.getByText("Tell our team what happened. The customer does not see this.")).toBeTruthy();

    const send = card.getByRole("button", { name: "Send to our team" });
    expect(send).toHaveProperty("disabled", true); // nothing written yet
    fireEvent.change(card.getByLabelText("Your answer to our team"), { target: { value: "  Sorry, it was left on the counter. " } });
    fireEvent.click(send);
    fireEvent.click(send);
    expect(await card.findByText("Our team has your answer")).toBeTruthy();
    expect(api.partner.replyToComplaint.mock.calls).toEqual([["r-main", "t-1", "Sorry, it was left on the counter."]]);
    expect(card.getByText("Sent 25 Dec, 7:05 PM")).toBeTruthy();
    expect(card.getByRole("button", { name: "Change your answer" })).toHaveProperty("disabled", true); // it is what our team has
    expect(api.partner.complaints).toHaveBeenCalledTimes(1); // the answer was enough to know
  });

  it("starts from the answer that our team has: writing again takes its place", async () => {
    api.partner.complaints.mockResolvedValueOnce([complaint({ shop_response: { ...answered, by_name: "Bisi" } })]);
    show();
    const field = await screen.findByLabelText("Your answer") as HTMLTextAreaElement;
    expect(field.value).toBe("Sorry, it was left on the counter.");
    expect(screen.getByText("Sent 25 Dec, 7:05 PM by Bisi")).toBeTruthy();
    fireEvent.change(field, { target: { value: "It was in the second bag." } });
    fireEvent.click(screen.getByRole("button", { name: "Change your answer" }));
    await waitFor(() => expect(api.partner.replyToComplaint).toHaveBeenCalledWith("r-main", "t-1", "It was in the second bag."));
  });

  it("shows what a colleague answered on another screen meanwhile, and leaves what somebody is writing here", async () => {
    const others = [complaint(), complaint({ id: "t-2", order_code: "OTHER1" })];
    api.partner.complaints.mockResolvedValueOnce(others);
    const qc = show();
    const [first, second] = await screen.findAllByRole("textbox") as HTMLTextAreaElement[];
    fireEvent.change(second!, { target: { value: "It was in the bag" } });
    api.partner.complaints.mockResolvedValueOnce(others.map((c) => ({ ...c, shop_response: { ...answered, by_name: "Bisi" } })));
    await act(() => qc.invalidateQueries({ queryKey: ["complaints", "r-main"] })); // the page does it every two minutes
    await waitFor(() => expect(first!.value).toBe("Sorry, it was left on the counter."));
    expect(screen.getAllByText("Sent 25 Dec, 7:05 PM by Bisi")).toHaveLength(2);
    expect(second!.value).toBe("It was in the bag");
  });

  it("keeps what was written when it can't be sent, with the server's reason", async () => {
    const no = "Our team has closed this complaint already";
    api.partner.replyToComplaint.mockRejectedValueOnce(new ApiError(409, "invalid_transition", no));
    show();
    const field = await screen.findByLabelText("Your answer to our team") as HTMLTextAreaElement;
    fireEvent.change(field, { target: { value: "It was in the bag" } });
    fireEvent.click(screen.getByRole("button", { name: "Send to our team" }));
    expect((await screen.findByRole("alert")).textContent).toBe(no);
    expect(field.value).toBe("It was in the bag");
  });

  it("can't be answered any more once our team has closed it", async () => {
    api.partner.complaints.mockResolvedValueOnce([
      complaint({ can_reply: false, status: "resolved", shop_response: answered }), complaint({ id: "t-2", order_code: null, order_id: null, lines: [], can_reply: false, status: "closed" }),
    ]);
    show();
    const [first, second] = await screen.findAllByRole("article");
    expect(second!.getAttribute("aria-label")).toBe("Something is missing"); // without an order there is none to name
    expect(within(first!).getByText("Sorry, it was left on the counter.")).toBeTruthy();
    expect(within(second!).getByText("Our team closed it without an answer from you.")).toBeTruthy();
    expect(screen.getAllByText("Closed")).toHaveLength(2);
    expect(screen.queryByRole("button")).toBeNull();
    expect(within(second!).queryByRole("link")).toBeNull();
  });

  it("says that there are none, or that they can't be read", async () => {
    api.partner.complaints.mockRejectedValueOnce(new ApiError(403, "forbidden", "You do not have access to this shop")).mockResolvedValueOnce([]);
    show();
    expect(await screen.findByText("You do not have access to this shop")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("No complaints")).toBeTruthy();
  });
});
