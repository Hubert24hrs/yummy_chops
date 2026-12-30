import { ApiError, type MyTicket, type NewTicket, type Order } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense, type ComponentProps } from "react";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 });

const NOTHING = { reply: false, photo: false, escalate: false, reopen: false, rate: false };
/** As the server answered a shop on 25 December 2026. */
const request = (over: Partial<MyTicket> = {}): MyTicket => ({
  id: "t-1", reference: "HELP-UDV9RH", order_id: null, order_code: null, restaurant_name: "Jollof Junction", category: "account", category_label: "My account",
  description: "We moved to a new address", lines: [], photos: 0, payment_reference: null, status: "open", status_label: "Waiting for our team",
  resolution: null, messages: [], resolved_at: null, rating: null, rating_comment: null, created_at: "2025-12-25T17:45:55Z", updated_at: "2025-12-25T17:45:55Z",
  refund: null, answer_text: "We aim to answer within 24 hours.", can: { ...NOTHING, reply: true, photo: true }, ...over,
});
/** What the server has now. */
let saved: MyTicket;
const becomes = (over: Partial<MyTicket>) => async () => (saved = { ...saved, ...over });
const api = {
  catalog: { publicConfig: vi.fn(async (): Promise<Record<string, unknown>> => ({})) },
  partner: { orders: vi.fn(async () => [{ id: "o-1", short_code: "6YXXN3", created_at: "2025-12-25T12:05:00Z" }] as Order[]) },
  support: {
    mine: vi.fn(async (_role: string): Promise<MyTicket[]> => [saved]),
    get: vi.fn(async (_id: string) => saved),
    open: vi.fn(async (_body: NewTicket) => saved),
    reply: vi.fn(async (_id: string, _text: string) => saved),
    addPhoto: vi.fn(async (_id: string, _data: string) => saved),
    photo: vi.fn(async (_id: string, n: number) => new Blob([`photo ${n}`])),
    escalate: vi.fn(async (_id: string, _reason: string) => saved),
    reopen: vi.fn(async (_id: string, _text: string) => saved),
    rate: vi.fn(async (_id: string, _stars: number, _comment?: string) => saved),
  },
};
const goTo = vi.fn();
const shrink = vi.fn(async (_file: File, _maxSide?: number) => "data:image/jpeg;base64,AAAA");
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("@/lib/photo", async (orig) => ({ ...(await orig<typeof import("@/lib/photo")>()), shrinkPhoto: (...args: [File, number?]) => shrink(...args) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: goTo }) }));
vi.mock("next/link", () => ({ default: (props: ComponentProps<"a">) => <a {...props} /> }));

const { default: HelpPage } = await import("./page");
const { default: RequestPage } = await import("./[tid]/page");
const known = <T,>(value: T) => Object.assign(Promise.resolve(value), { status: "fulfilled", value });
function show(page: "list" | "request" = "request") {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Suspense fallback={<p>Loading</p>}>
        {page === "list" ? <HelpPage params={known({ rid: "r-main" })} /> : <RequestPage params={known({ rid: "r-main", tid: "t-1" })} />}
      </Suspense>
    </QueryClientProvider>,
  );
}
const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

const freed = vi.fn();
beforeAll(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
  let n = 0;
  URL.createObjectURL = () => `blob:photo-${(n += 1)}`;
  URL.revokeObjectURL = freed;
});
beforeEach(() => { saved = request(); });
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("a shop's own requests", () => {
  it("lists them with the last thing that was said", async () => {
    api.support.mine.mockResolvedValueOnce([
      request({ order_code: "6YXXN3", status: "in_progress", status_label: "Our team is on it", messages: [{ at: "2025-12-25T18:00:00Z", from: "team", text: "We changed it" }], updated_at: "2025-12-25T18:00:00Z" }),
      { ...request({ id: "t-0" }), messages: undefined, reference: undefined, restaurant_name: undefined, category_label: undefined, status_label: undefined, can: undefined }, // from before
    ]);
    show("list");
    const [now, before] = await screen.findAllByRole("link");
    expect(now!.getAttribute("href")).toBe("/r/r-main/help/t-1");
    expect(now!.textContent).toBe("My account · order 6YXXN3Our team is on itYummy Chops: We changed itHELP-UDV9RH · Jollof Junction · 25 Dec, 7:00 PM");
    expect(before!.textContent).toBe("accountopenWe moved to a new address25 Dec, 6:45 PM");
    expect(api.support.mine).toHaveBeenCalledWith("shop"); // not what the same person asked as a customer
  });

  it("sends a new one once, and opens it", async () => {
    api.support.mine.mockResolvedValueOnce([]);
    show("list");
    expect(await screen.findByText("How can we help?")).toBeTruthy();
    press("Ask our team");
    await screen.findByRole("option", { name: "6YXXN3 · 25 Dec, 1:05 PM" });
    const about = screen.getByLabelText("What is it about?") as HTMLSelectElement;
    expect([...about.options].map((o) => o.text)).toEqual(["Pay and payouts", "A rider", "My account", "Something else"]);
    expect(screen.getByRole("button", { name: "Send" })).toHaveProperty("disabled", true);
    type("What is it about?", "rider");
    type("Which order?", "o-1");
    type("What happened?", "He was rude to my staff ");
    let done!: () => void;
    api.support.open.mockImplementationOnce(() => new Promise((r) => { done = () => r(saved); }));
    press("Send");
    press("Send");
    await waitFor(() => expect(screen.getByRole("button", { name: "Send" })).toHaveProperty("disabled", true));
    expect(api.support.open.mock.calls).toEqual([[
      { role: "shop", restaurant_id: "r-main", category: "rider", description: "He was rude to my staff", order_id: "o-1" },
    ]]);
    await act(async () => done());
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("/r/r-main/help/t-1"));
    press("Send"); // the page has not changed yet
    expect(api.support.open).toHaveBeenCalledTimes(1);
  });

  it("keeps what was written when it can't be sent", async () => {
    show("list");
    press((await screen.findByRole("button", { name: "Ask our team" })).textContent!.trim());
    type("What happened?", "Pay");
    api.support.open.mockRejectedValueOnce(new ApiError(422, "validation_failed", "Tell us what happened in a few words"));
    press("Send");
    expect((await screen.findByRole("alert")).textContent).toBe("Tell us what happened in a few words");
    expect((screen.getByLabelText("What happened?") as HTMLTextAreaElement).value).toBe("Pay");
    expect(api.support.open.mock.calls[0]![0]).toMatchObject({ category: "payment", order_id: undefined });
    expect(goTo).not.toHaveBeenCalled();
  });

  it("names the other ways to reach our team, but only those that there are", async () => {
    api.catalog.publicConfig.mockResolvedValueOnce({
      support: { whatsapp: "", phone: "+234 700 000 0000", email: "help@yummychops.test", hours: "Every day, 8am to 10pm", placeholders: true },
    });
    show("list");
    const others = within(await screen.findByRole("region", { name: "Other ways to reach us" }));
    expect(others.getAllByRole("link").map((a) => [a.textContent, a.getAttribute("href")])).toEqual([
      ["Call us +234 700 000 0000", "tel:+2347000000000"], ["Email help@yummychops.test", "mailto:help@yummychops.test"],
    ]);
    expect(others.getByText("Every day, 8am to 10pm")).toBeTruthy();
    cleanup();

    api.catalog.publicConfig.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    show("list");
    expect(await screen.findByRole("link", { name: /My account/ })).toBeTruthy();
    expect(screen.queryByRole("region", { name: "Other ways to reach us" })).toBeNull();
  });

  it("says why they can't be read", async () => {
    api.support.mine.mockRejectedValueOnce(new ApiError(0, "network_error", "We couldn't reach Yummy Chops."));
    show("list");
    expect(await screen.findByText("We couldn't reach Yummy Chops.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("link", { name: /My account/ })).toBeTruthy();
  });
});

describe("a request to our team", () => {
  it("is a conversation, and an answer is sent once", async () => {
    saved = request({
      order_id: "o-1", order_code: "6YXXN3", messages: [{ at: "2025-12-25T18:00:00Z", from: "team", text: "Which street?" }, { at: "2025-12-25T18:05:00Z", from: "shop", text: "Allen Avenue" }],
    });
    show();
    expect(await screen.findByRole("heading", { name: "My account" })).toBeTruthy();
    expect(screen.getByText("HELP-UDV9RH · Jollof Junction")).toBeTruthy();
    expect(screen.getByText("Waiting for our team")).toBeTruthy();
    expect(screen.getByText("We aim to answer within 24 hours.")).toBeTruthy();
    expect(screen.getByRole("link", { name: "See order 6YXXN3" }).getAttribute("href")).toBe("/r/r-main/orders?order=o-1");
    const said = () => within(screen.getByRole("list", { name: "What was written" })).getAllByRole("listitem").map((li) => li.textContent);
    expect(said()).toEqual(["You · 25 Dec, 6:45 PMWe moved to a new address", "Yummy Chops · 25 Dec, 7:00 PMWhich street?", "You · 25 Dec, 7:05 PMAllen Avenue"]);
    expect(screen.queryByRole("button", { name: /manager|not solved/ })).toBeNull(); // `can` does not say so

    type("Write to our team", " Number 12 ");
    api.support.reply.mockImplementationOnce(becomes({ messages: [...saved.messages!, { at: "2025-12-25T18:10:00Z", from: "shop", text: "Number 12" }] }));
    press("Send");
    press("Send");
    await waitFor(() => expect(said()).toHaveLength(4));
    expect(api.support.reply.mock.calls).toEqual([["t-1", "Number 12"]]);
    await waitFor(() => expect((screen.getByLabelText("Write to our team") as HTMLTextAreaElement).value).toBe(""));
  });

  it("copies the number that somebody says on the phone", async () => {
    const written = vi.fn(async () => undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText: written }, configurable: true });
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Copy number" }));
    expect(await screen.findByRole("button", { name: "Copied" })).toBeTruthy();
    expect(written).toHaveBeenCalledWith("HELP-UDV9RH");
  });

  it("shows its private photos and gives their addresses back, and takes another one, made smaller", async () => {
    saved = request({ photos: 1 });
    const page = show();
    const src = () => screen.getAllByRole("img").map((img) => img.getAttribute("src"));
    expect((await screen.findByAltText("Your photo 1")).getAttribute("src")).toMatch(/^blob:photo-/);
    expect(api.support.photo.mock.calls).toEqual([["t-1", 0]]);
    api.support.addPhoto.mockImplementationOnce(becomes({ photos: 2, can: { ...NOTHING, reply: true } }));
    const file = new File(["x"], "street.jpg", { type: "image/jpeg" });
    fireEvent.change(screen.getByLabelText("Add a photo"), { target: { files: [file] } });
    expect(await screen.findByAltText("Your photo 2")).toBeTruthy();
    expect(shrink).toHaveBeenCalledWith(file, 1600);
    expect(api.support.addPhoto).toHaveBeenCalledWith("t-1", "data:image/jpeg;base64,AAAA");
    expect(screen.queryByLabelText("Add a photo")).toBeNull(); // it has all it can take
    const shown = src();
    page.unmount();
    expect(freed.mock.calls.flat()).toEqual(expect.arrayContaining(shown));
  });

  it("goes to a manager when nobody solved it, with or without a word about why", async () => {
    saved = request({ can: { ...NOTHING, reply: true, escalate: true } });
    show();
    const opener = await screen.findByRole("button", { name: "This is not solved: ask a manager" });
    opener.focus();
    fireEvent.click(opener);
    api.support.escalate.mockRejectedValueOnce(new ApiError(409, "invalid_transition", "It is with a senior member of our team already"));
    const box = within(screen.getByRole("dialog", { name: "Ask a manager" }));
    fireEvent.click(box.getByRole("button", { name: "Send" }));
    expect((await box.findByRole("alert")).textContent).toBe("It is with a senior member of our team already");
    fireEvent.change(box.getByLabelText("What is still open?"), { target: { value: "Nobody called" } });
    api.support.escalate.mockImplementationOnce(becomes({ status: "escalated", status_label: "Passed on to a senior member of our team", can: { ...NOTHING, reply: true } }));
    fireEvent.click(box.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("Passed on to a senior member of our team")).toBeTruthy();
    expect(api.support.escalate.mock.calls).toEqual([["t-1", ""], ["t-1", "Nobody called"]]);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    // The button that opened it is gone: the conversation has the focus, not the top of the page.
    expect(document.activeElement).toBe(screen.getByRole("heading", { name: "My account" }).closest('[tabindex="-1"]'));
  });

  it("can be opened again, or our help rated, once it is solved", async () => {
    saved = request({ status: "resolved", status_label: "Solved", answer_text: null, can: { ...NOTHING, reopen: true, rate: true } });
    show();
    expect(await screen.findByText("Solved")).toBeTruthy();
    expect(screen.queryByLabelText("Write to our team")).toBeNull();
    expect(screen.getByRole("button", { name: "Send" })).toHaveProperty("disabled", true); // no stars yet
    fireEvent.click(screen.getByRole("radio", { name: "4 of 5 stars" }));
    type("Anything to add?", "Quick");
    api.support.rate.mockImplementationOnce(becomes({ rating: 4, rating_comment: "Quick", can: { ...NOTHING, reopen: true } }));
    press("Send");
    expect(await screen.findByText("You gave our help 4 of 5 stars. “Quick”")).toBeTruthy();
    expect(api.support.rate.mock.calls).toEqual([["t-1", 4, "Quick"]]);

    press("It is not solved");
    const box = within(screen.getByRole("dialog", { name: "It is not solved" }));
    expect(box.getByRole("button", { name: "Send" })).toHaveProperty("disabled", true); // our team has to know why
    fireEvent.change(box.getByLabelText("What is still wrong?"), { target: { value: "The old address is still there" } });
    api.support.reopen.mockImplementationOnce(becomes({ status: "open", status_label: "Waiting for our team", can: { ...NOTHING, reply: true } }));
    fireEvent.click(box.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("Waiting for our team")).toBeTruthy();
    expect(api.support.reopen).toHaveBeenCalledWith("t-1", "The old address is still there");
  });

  it("shows an answer from before conversations were kept, and offers nothing that the server does not", async () => {
    const { messages: _messages, reference: _reference, category_label: _category, status_label: _status, can: _can, photos: _photos, ...old } = request({ resolution: "We changed it", status: "resolved", answer_text: undefined });
    saved = old;
    show();
    expect(await screen.findByText("We changed it")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "account" })).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("says when it does not exist", async () => {
    api.support.get.mockRejectedValueOnce(new ApiError(404, "not_found", "Request not found"));
    show();
    expect(await screen.findByText("Request not found")).toBeTruthy();
    expect(screen.getByRole("link", { name: "All your requests" }).getAttribute("href")).toBe("/r/r-main/help");
  });
});
