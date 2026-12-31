import { ApiError, type MyTicket, type PersonalNotice } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense, type ComponentProps } from "react";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 });

const NOTHING = { reply: false, photo: false, escalate: false, reopen: false, rate: false };
/** As the server answered on 25 December 2026. */
const answered: MyTicket = {
  id: "t1", reference: "HELP-6XMF9A", order_id: "o1", order_code: "6YXXN3", restaurant_name: "Jollof Junction", category: "missing_item",
  category_label: "Something is missing", description: "The drink was not in the bag.", lines: [{ line: 0, name: "Party Jollof Rice", quantity: 1 }], photos: 0,
  payment_reference: null, status: "in_progress", status_label: "Our team is on it", resolution: "Sorry! We asked for your money back.",
  messages: [
    { at: "2025-12-25T17:45:54Z", from: "team", text: "Sorry! We asked for your money back." }, { at: "2025-12-25T17:50:00Z", from: "customer", text: "Thank you" },
  ],
  resolved_at: null, rating: null, rating_comment: null, created_at: "2025-12-25T17:45:53Z", updated_at: "2025-12-25T17:50:00Z",
  refund: { id: "r1", amount_kobo: 550_000, status: "reviewing", text: "We are checking this refund, and tell you as soon as it is decided." },
  answer_text: "We aim to answer within 2 hours.", can: { ...NOTHING, reply: true, photo: true, escalate: true },
};
/** What the server has now. */
let saved: MyTicket;
let notices: PersonalNotice[];
const becomes = (over: Partial<MyTicket>) => async () => (saved = { ...saved, ...over });
const api = {
  support: {
    get: vi.fn(async (_id: string) => saved),
    reply: vi.fn(async (_id: string, _text: string) => saved),
    addPhoto: vi.fn(async (_id: string, _data: string) => saved),
    photo: vi.fn(async (_id: string, n: number) => new Blob([`photo ${n}`])),
    escalate: vi.fn(async (_id: string, _reason: string) => saved),
    reopen: vi.fn(async (_id: string, _text: string) => saved),
    rate: vi.fn(async (_id: string, _stars: number, _comment?: string) => saved),
  },
  me: {
    notifications: vi.fn(async (_app: string) => notices),
    readNotifications: vi.fn(async (_ids: string[], _app: string) => ({ unread: 0 })),
  },
};
const smaller = vi.fn(async (_photo: File) => "data:image/jpeg;base64,AAAA");
vi.mock("@/lib/api", () => ({ useApi: () => api }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: { uid: "u1" } }) }));
vi.mock("@/lib/photo", () => ({ smallerPhoto: (photo: File) => smaller(photo) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("next/link", () => ({ default: (props: ComponentProps<"a">) => <a {...props} /> }));

const { default: RequestPage } = await import("./page");
const known = <T,>(value: T) => Object.assign(Promise.resolve(value), { status: "fulfilled", value });
function show(over: Partial<MyTicket> = {}) {
  saved = { ...answered, ...over };
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><Suspense fallback={<p>Loading</p>}><RequestPage params={known({ id: "t1" })} /></Suspense></QueryClientProvider>);
  return qc;
}
const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

const freed = vi.fn();
beforeAll(() => {
  let n = 0;
  URL.createObjectURL = () => `blob:photo-${(n += 1)}`;
  URL.revokeObjectURL = freed;
});
beforeEach(() => { notices = []; });
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("one request to our team", () => {
  it("shows its number, what was asked, the conversation, the refund and when we answer", async () => {
    show();
    expect(await screen.findByRole("heading", { level: 1, name: "Something is missing" })).toBeTruthy();
    expect(screen.getByText("HELP-6XMF9A")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Order #6YXXN3 · Jollof Junction" }).getAttribute("href")).toBe("/orders/o1");
    expect(screen.getByRole("status").textContent).toBe("Our team is on itWe aim to answer within 2 hours.");
    const written = within(screen.getByRole("list", { name: "What was written" })).getAllByRole("listitem").filter((li) => li.querySelector("time"));
    expect(written.map((li) => li.textContent)).toEqual([
      "You · 25 Dec, 6:45 PM1 × Party Jollof RiceThe drink was not in the bag.",
      "Our team · 25 Dec, 6:45 PMSorry! We asked for your money back.",
      "You · 25 Dec, 6:50 PMThank you",
    ]);
    expect(screen.getByRole("heading", { name: "Refund of ₦5,500" }).parentElement!.textContent).toContain("We are checking this refund, and tell you as soon as it is decided.");
    expect(screen.queryByRole("link", { name: "Add bank details" })).toBeNull();
    expect(screen.getByRole("link", { name: "All your requests" }).getAttribute("href")).toBe("/support");
  });

  it("copies the number to pass it on", async () => {
    const writeText = vi.fn(async () => undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    show();
    await screen.findByText("HELP-6XMF9A");
    press("Copy number");
    expect(await screen.findByRole("button", { name: "Copied" })).toBeTruthy();
    expect(writeText).toHaveBeenCalledWith("HELP-6XMF9A");
    Reflect.deleteProperty(navigator, "clipboard");
  });

  it("a refund that needs a bank account leads to the order, where it is added", async () => {
    show({ refund: { id: "r1", amount_kobo: 550_000, status: "needs_details", text: "We need your bank details to send it." } });
    expect((await screen.findByRole("link", { name: "Add bank details" })).getAttribute("href")).toBe("/orders/o1");
  });

  it("shows the photos that were sent, only with the sign-in, and frees them again", async () => {
    show({ photos: 2 });
    expect((await screen.findByRole("img", { name: "Your photo 1" })).getAttribute("src")).toMatch(/^blob:/);
    expect(await screen.findByRole("img", { name: "Your photo 2" })).toBeTruthy();
    expect(api.support.photo.mock.calls).toEqual([["t1", 0], ["t1", 1]]);
    cleanup();
    expect(freed).toHaveBeenCalledTimes(2);
  });

  it("has a button only for what the server allows", async () => {
    show({ can: NOTHING });
    await screen.findByText("HELP-6XMF9A");
    expect(screen.getAllByRole("button")).toEqual([screen.getByRole("button", { name: "Copy number" })]);
    expect(screen.queryByLabelText("Write to our team")).toBeNull();
    expect(screen.queryByLabelText("Add a photo")).toBeNull();
  });

  it("an answer from before the conversations were kept is shown with what it has", async () => {
    show({ reference: undefined, order_code: undefined, category_label: undefined, status_label: undefined, lines: undefined, photos: undefined, messages: undefined, refund: undefined, answer_text: undefined, can: undefined });
    expect(await screen.findByRole("heading", { level: 1, name: "Your request" })).toBeTruthy();
    expect(screen.getByText("Sorry! We asked for your money back.")).toBeTruthy();
    expect(screen.queryAllByRole("button")).toHaveLength(0);
  });

  it("says so when it can't be read, and tries again", async () => {
    api.support.get.mockRejectedValueOnce(new ApiError(404, "not_found", "Ticket not found"));
    show();
    expect(await screen.findByText("Ticket not found")).toBeTruthy();
    press("Try again");
    expect(await screen.findByText("HELP-6XMF9A")).toBeTruthy();
  });
});

describe("what somebody can do with their request", () => {
  it("writes to our team: once, also when it is pressed twice, and the words stay when it fails", async () => {
    show();
    await screen.findByText("HELP-6XMF9A");
    expect(screen.getByRole("button", { name: "Send" }).hasAttribute("disabled")).toBe(true);
    api.support.reply.mockRejectedValueOnce(new ApiError(409, "invalid_transition", "This ticket is closed. Say that it is not solved to open it again"));
    type("Write to our team", "  When does it arrive?  ");
    press("Send");
    expect((await screen.findByRole("alert")).textContent).toBe("This ticket is closed. Say that it is not solved to open it again");
    expect(screen.getByLabelText<HTMLTextAreaElement>("Write to our team").value).toBe("  When does it arrive?  ");

    api.support.reply.mockImplementationOnce(becomes({ messages: [{ at: "2025-12-25T18:00:00Z", from: "customer", text: "When does it arrive?" }] }));
    const send = screen.getByRole("button", { name: "Send" });
    fireEvent.click(send);
    fireEvent.click(send);
    await waitFor(() => expect(screen.getByLabelText<HTMLTextAreaElement>("Write to our team").value).toBe(""));
    expect(within(screen.getByRole("list", { name: "What was written" })).getByText("When does it arrive?")).toBeTruthy();
    expect(api.support.reply.mock.calls).toEqual([["t1", "When does it arrive?"], ["t1", "When does it arrive?"]]); // the refused one, and one more
  });

  it("adds a photo, made smaller first, and says why one was not taken", async () => {
    show();
    const field = await screen.findByLabelText("Add a photo");
    const photo = new File(["x"], "bag.jpg", { type: "image/jpeg" });
    smaller.mockRejectedValueOnce(new Error("We can't open this photo. Choose another one, or take a new one."));
    fireEvent.change(field, { target: { files: [photo] } });
    expect((await screen.findByRole("alert")).textContent).toMatch(/^We can't open this photo/);
    expect(api.support.addPhoto).not.toHaveBeenCalled();

    api.support.addPhoto.mockImplementationOnce(becomes({ photos: 1 }));
    fireEvent.change(screen.getByLabelText("Add a photo"), { target: { files: [photo] } });
    expect(await screen.findByRole("img", { name: "Your photo 1" })).toBeTruthy();
    expect(smaller).toHaveBeenLastCalledWith(photo);
    expect(api.support.addPhoto).toHaveBeenCalledWith("t1", "data:image/jpeg;base64,AAAA");
  });

  it("asks a manager, with or without words", async () => {
    show();
    await screen.findByText("HELP-6XMF9A");
    press("This is not solved: ask a manager");
    const sheet = screen.getByRole("dialog", { name: "Ask a manager" });
    api.support.escalate.mockImplementationOnce(becomes({ status: "escalated", status_label: "Passed on to a senior member of our team", can: { ...NOTHING, reply: true } }));
    fireEvent.click(within(sheet).getByRole("button", { name: "Send" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.support.escalate).toHaveBeenCalledWith("t1", "");
    expect(screen.getByRole("status").textContent).toContain("Passed on to a senior member of our team");
    expect(screen.queryByRole("button", { name: /ask a manager/ })).toBeNull();
  });

  it("says that it is not solved, and what is still wrong", async () => {
    show({ status: "resolved", status_label: "Solved", can: { ...NOTHING, reopen: true, rate: true }, answer_text: null });
    await screen.findByText("Solved");
    press("It is not solved");
    const sheet = within(screen.getByRole("dialog", { name: "It is not solved" }));
    fireEvent.click(sheet.getByRole("button", { name: "Send" }));
    expect(sheet.getByRole("alert").textContent).toBe("Tell us in a few words what is still wrong");
    api.support.reopen.mockRejectedValueOnce(new ApiError(409, "invalid_transition", "This ticket is closed for good. Please open a new one and mention HELP-6XMF9A"));
    fireEvent.change(sheet.getByLabelText("What is still wrong?"), { target: { value: "It is still not there" } });
    fireEvent.click(sheet.getByRole("button", { name: "Send" }));
    expect((await sheet.findByRole("alert")).textContent).toMatch(/^This ticket is closed for good/);
    api.support.reopen.mockImplementationOnce(becomes({ status: "open", status_label: "Waiting for our team", can: { ...NOTHING, reply: true } }));
    fireEvent.click(sheet.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("Waiting for our team")).toBeTruthy();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.support.reopen).toHaveBeenLastCalledWith("t1", "It is still not there");
  });

  it("gives stars once it is solved", async () => {
    show({ status: "resolved", status_label: "Solved", can: { ...NOTHING, rate: true }, answer_text: null });
    const stars = await screen.findByRole("radiogroup", { name: "How was our help?" });
    expect(screen.getByRole("button", { name: "Send" }).hasAttribute("disabled")).toBe(true); // none chosen yet
    fireEvent.click(within(stars).getByRole("radio", { name: "4 stars" }));
    type("Anything to add?", "Fast");
    api.support.rate.mockImplementationOnce(becomes({ rating: 4, rating_comment: "Fast", can: NOTHING }));
    press("Send");
    expect(await screen.findByText("You gave our help 4 of 5 stars. “Fast”")).toBeTruthy();
    expect(api.support.rate).toHaveBeenCalledWith("t1", 4, "Fast");
    expect(screen.queryByRole("radiogroup")).toBeNull();
  });
});

describe("the notices about a request", () => {
  const notice = (over: Partial<PersonalNotice>): PersonalNotice => ({
    id: "n1", kind: "support", title: "Our team answered", body: "Sorry!", data: { ticket_id: "t1", role: "customer" }, created_at: "2025-12-25T17:45:54Z", read_at: null, ...over,
  });

  it("are read once the answer is on the screen, and only those about it", async () => {
    notices = [notice({}), notice({ id: "n2", data: { ticket_id: "t9" } }), notice({ id: "n3", read_at: "2025-12-25T17:46:00Z" })];
    const qc = show();
    await waitFor(() => expect(api.me.readNotifications).toHaveBeenCalledWith(["n1"], "customer"));
    await waitFor(() => expect(qc.getQueryData<PersonalNotice[]>(["notices"])!.map((n) => Boolean(n.read_at))).toEqual([true, false, true]));
    expect(api.me.readNotifications).toHaveBeenCalledTimes(1);
  });

  it("stay new when the request could not be shown", async () => {
    notices = [notice({})];
    api.support.get.mockRejectedValue(new ApiError(404, "not_found", "Ticket not found"));
    show();
    await screen.findByText("Ticket not found");
    expect(api.me.readNotifications).not.toHaveBeenCalled();
    api.support.get.mockImplementation(async () => saved);
  });
});
