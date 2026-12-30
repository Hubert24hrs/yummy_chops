import { ApiError } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

const agents = {
  chat: vi.fn(async (): Promise<object> => ({ thread_id: "t1", status: "ok", reply: "Jollof with chicken.", cards: [], approval: null })),
  approve: vi.fn(async (_thread: string, _approved: boolean, _call: string): Promise<object> => ({ thread_id: "t1", status: "ok", reply: "Order placed.", cards: [], approval: null })),
};
const api = {
  me: { addresses: vi.fn(async () => [] as object[]) },
  support: { reportAnswer: vi.fn(async (_body: object): Promise<object> => ({ id: "k1" })) },
};
vi.mock("@/lib/api", () => ({ useApi: () => api, useAgentsApi: () => agents }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: { uid: "u1" }, loading: false }) }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams({ q: "Tell me about the Jollof rice from Mama Put." }),
  usePathname: () => "/assistant",
}));
vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a>,
}));

const { Chat, ReplyText } = await import("./chat");
const { LocationProvider } = await import("@/lib/location");

beforeAll(() => {
  Element.prototype.scrollIntoView ??= () => undefined; // not in jsdom
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("Ask Yummy with a question in the link", () => {
  it("puts the question in the message box and sends it only when the customer presses Send", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><LocationProvider><Chat /></LocationProvider></QueryClientProvider>);
    const box = screen.getByLabelText("Message") as HTMLInputElement;
    expect(box.value).toBe("Tell me about the Jollof rice from Mama Put.");
    await waitFor(() => expect(api.me.addresses).toHaveBeenCalled());
    await new Promise((done) => setTimeout(done, 50));
    expect(agents.chat).not.toHaveBeenCalled(); // opening the link says nothing to Yummy

    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(agents.chat).toHaveBeenCalledTimes(1));
    expect(agents.chat).toHaveBeenCalledWith(expect.objectContaining({ message: "Tell me about the Jollof rice from Mama Put.", channel: "web" }));
    expect(await screen.findByText("Jollof with chicken.")).toBeTruthy();
  });

  it("keeps working in browsers whose scrollIntoView returns a promise, as Chrome's now does", async () => {
    // An effect that returned that promise gave React a "clean-up" that is not a function: the page crashed
    // ("destroy is not a function", "This page couldn't load") as soon as the customer sent a message.
    const original = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = () => Promise.resolve() as unknown as void;
    try {
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      render(<QueryClientProvider client={qc}><LocationProvider><Chat /></LocationProvider></QueryClientProvider>);
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
      expect(await screen.findByText("Jollof with chicken.")).toBeTruthy();
      expect(screen.getByLabelText("Message")).toBeTruthy();
    } finally {
      Element.prototype.scrollIntoView = original;
    }
  });
});

it("brings the end of an answer into view, and moves nothing when the page opens", async () => {
  const toView = vi.fn();
  const original = Element.prototype.scrollIntoView;
  Element.prototype.scrollIntoView = toView;
  try {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><LocationProvider><Chat /></LocationProvider></QueryClientProvider>);
    await waitFor(() => expect(api.me.addresses).toHaveBeenCalled());
    expect(toView).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await screen.findByText("Jollof with chicken.");
    expect(toView).toHaveBeenLastCalledWith(expect.objectContaining({ block: "end" }));
    expect((toView.mock.contexts.at(-1) as Element).previousElementSibling!.textContent).toContain("Jollof with chicken."); // right after it
  } finally {
    Element.prototype.scrollIntoView = original;
  }
});

it("counts paid orders in words that people use", async () => {
  const card = (paid_orders: number) => ({ type: "order_totals", total_spent: "₦2,500", paid_orders, spent_this_month: "₦2,500", by_service: {} });
  agents.chat.mockResolvedValueOnce({ thread_id: "t1", status: "ok", reply: "Here it is.", cards: [card(1), card(40)], approval: null });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><LocationProvider><Chat /></LocationProvider></QueryClientProvider>);
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  expect(await screen.findByText("1 paid order · ₦2,500 this month")).toBeTruthy();
  expect(screen.getByText("40 paid orders · ₦2,500 this month")).toBeTruthy();
});

describe("reporting one of Yummy's answers", () => {
  // Google Play asks every app with AI answers for this, without leaving the app; the website does the same.
  const chat = async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><LocationProvider><Chat /></LocationProvider></QueryClientProvider>);
    expect(screen.queryByRole("button", { name: "Report this answer" })).toBeNull(); // the greeting is ours, not the AI's
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await screen.findByText("Jollof with chicken.");
  };

  it("sends the answer with its question to the team, once", async () => {
    await chat();
    fireEvent.click(screen.getByRole("button", { name: "Report this answer" }));
    fireEvent.click(screen.getByRole("button", { name: "It is offensive or unsafe" }));
    expect(await screen.findByText("Thank you. Our team will look at this answer.")).toBeTruthy();
    expect(api.support.reportAnswer.mock.calls).toEqual([
      [{ reason: "offensive", answer: "Jollof with chicken.", question: "Tell me about the Jollof rice from Mama Put." }],
    ]);
    expect(screen.queryByRole("button", { name: "Report this answer" })).toBeNull();
  });

  it("sends nothing when cancelled, and says when it did not get through", async () => {
    await chat();
    fireEvent.click(screen.getByRole("button", { name: "Report this answer" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(api.support.reportAnswer).not.toHaveBeenCalled();
    api.support.reportAnswer.mockRejectedValueOnce(new Error("We couldn't reach Yummy Chops."));
    fireEvent.click(screen.getByRole("button", { name: "Report this answer" }));
    fireEvent.click(screen.getByRole("button", { name: "It is wrong" }));
    expect((await screen.findByRole("alert")).textContent).toContain("couldn't reach");
    fireEvent.click(screen.getByRole("button", { name: "It is wrong" }));
    expect(await screen.findByText("Thank you. Our team will look at this answer.")).toBeTruthy();
  });

  it("offers no report under the order to approve, whose words are ours", async () => {
    agents.chat.mockResolvedValueOnce({
      thread_id: "t1", status: "approval_required", reply: null, cards: [],
      approval: { tool: "place_order", tool_call_id: "c1", preview: { title: "Place this order?", message: "₦4,500" } },
    });
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><LocationProvider><Chat /></LocationProvider></QueryClientProvider>);
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await screen.findByText("Place this order?");
    expect(screen.queryByRole("button", { name: "Report this answer" })).toBeNull();
  });
});

describe("where Yummy delivers to", () => {
  const home = { id: "a1", label: "Home", line1: "5 Admiralty Way", area: "Lekki Phase 1", building: "Flat 4", location: { lat: 6.4478, lng: 3.4723 }, contact_phone: null };
  const asked = () => agents.chat.mock.calls.map((call) => (call as unknown as [{ delivery_address?: Record<string, unknown> }])[0].delivery_address);

  it("goes with every message, from the saved address, with the number the rider calls", async () => {
    window.localStorage.setItem("gudmeal.contact-phone.v1", "+2348031234567");
    let arrive: (list: object[]) => void = () => undefined;
    api.me.addresses.mockImplementationOnce(() => new Promise((done) => { arrive = done; }));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><LocationProvider><Chat /></LocationProvider></QueryClientProvider>);
    fireEvent.click(screen.getByRole("button", { name: "Send" })); // before the address book has arrived
    arrive([home]);
    expect(await screen.findByText("Jollof with chicken.")).toBeTruthy();
    expect(screen.getByText(/delivering to Flat 4, 5 Admiralty Way, Lekki Phase 1 ·/)).toBeTruthy(); // to the door, as it is saved
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "Order it" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(agents.chat).toHaveBeenCalledTimes(2));
    for (const address of asked()) expect(address).toMatchObject({ line1: "5 Admiralty Way", building: "Flat 4", contact_phone: "+2348031234567" });
    window.localStorage.clear();
  });
});

describe("what Yummy shows under an answer", () => {
  const ask = async (res: object) => {
    agents.chat.mockResolvedValueOnce({ thread_id: "t1", status: "ok", reply: "Here it is.", cards: [], approval: null, ...res });
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><LocationProvider><Chat /></LocationProvider></QueryClientProvider>);
    expect(document.body.textContent).not.toMatch(/pharmac|medicine/i); // nothing offers them while pharmacies wait for their licence
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
  };

  it("the way to the request that it has sent to our team", async () => {
    await ask({ cards: [{ type: "support_ticket", ticket_id: "tk1", reference: "HELP-7K2M9P" }] });
    expect((await screen.findByRole("link", { name: "Your request HELP-7K2M9P" })).getAttribute("href")).toBe("/support/tk1");
  });

  it("why a shop takes no orders now, in place of its minutes and its fee", async () => {
    await ask({ cards: [{ type: "restaurants", items: [
      { restaurant_id: "r1", name: "Ofada Hub", eta_minutes: 30, delivery_fee: "₦800" },
      { restaurant_id: "r2", name: "Mama Put", eta_minutes: null, delivery_fee: "₦900", no_orders_now: "Not taking orders right now, back at 6:30 PM" },
    ] }] });
    expect((await screen.findByRole("link", { name: /Ofada Hub/ })).textContent).toBe("Ofada Hub30 min · ₦800");
    expect(screen.getByRole("link", { name: /Mama Put/ }).textContent).toBe("Mama PutNot taking orders right now, back at 6:30 PM");
  });

  it("when a waybill is expected, and not once it was cancelled", async () => {
    const waybill = { type: "waybill_tracking", tracking_code: "YCWK7Q2MPX9", route: "Lagos to Enugu", expected: "Tue 5 Jan", delivered: false, history: ["Booked"] };
    await ask({ cards: [{ ...waybill, status: "On the way" }] });
    expect(await screen.findByText("Expected Tue 5 Jan")).toBeTruthy();
    cleanup();
    await ask({ cards: [{ ...waybill, status: "Cancelled" }] });
    expect(await screen.findByText("Cancelled")).toBeTruthy();
    expect(screen.queryByText(/Expected/)).toBeNull();
  });

  const order = {
    items: ["1 × Ofada rice"], subtotal: "₦3,500", delivery_fee: "₦800", service_fee: "₦200", vat: "₦15", discount: null, total: "₦4,515", estimated_arrival: "7:35 PM", service: "food",
  };
  const approve = (over: object) => ask({
    status: "approval_required", reply: null, approval: { tool: "confirm_order", tool_call_id: "c1", preview: { title: "Place order #AB12?", order: { ...order, ...over } } },
  });

  it("when an order arrives and what the delivery costs", async () => {
    await approve({ fulfillment: "delivery" });
    expect(await screen.findByText("Estimated arrival 7:35 PM")).toBeTruthy();
    expect(screen.getByText("₦800")).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/small order fee/i); // this one has none
    for (const name of ["Approve", "Not now"]) expect(screen.getByRole("button", { name }).className).toMatch(/\bmin-h-11\b/);
  });

  it("when an order to collect is ready, and nothing about a delivery", async () => {
    await approve({ fulfillment: "pickup", delivery_fee: "₦0" });
    expect(await screen.findByText("Ready about 7:35 PM")).toBeTruthy();
    expect(screen.queryByText(/Delivery|arrival|₦0$/)).toBeNull();
  });

  it("the small order fee, which is part of the service fee's amount here", async () => {
    await approve({ fulfillment: "delivery", service_fee: "₦500", service_fee_includes: "a small order fee of ₦300" });
    const fee = await screen.findByText("Includes a small order fee of ₦300");
    expect(fee.closest("div")!.textContent).toBe("Service feeIncludes a small order fee of ₦300₦500");
  });

  it("a waybill that is collected at the other end still has its price", async () => {
    await approve({ fulfillment: "pickup", service: "waybill", estimated_arrival: null });
    expect(await screen.findByText("Delivery")).toBeTruthy();
    expect(screen.queryByText(/Ready about/)).toBeNull();
  });
});

describe("an approval that did not get through", () => {
  it("can be given again: the card comes back instead of leaving the chat stuck", async () => {
    agents.chat.mockResolvedValueOnce({
      thread_id: "t1", status: "approval_required", reply: null, cards: [],
      approval: { tool: "place_order", tool_call_id: "c1", preview: { title: "Place this order?", message: "₦4,500" } },
    });
    agents.approve.mockRejectedValueOnce(new Error("offline"));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><LocationProvider><Chat /></LocationProvider></QueryClientProvider>);
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    fireEvent.click(await screen.findByRole("button", { name: /Approve/ }));
    expect(await screen.findByRole("alert")).toBeTruthy();
    fireEvent.click(await screen.findByRole("button", { name: /Approve/ }));
    expect(await screen.findByText("Order placed.")).toBeTruthy();
    expect(agents.approve).toHaveBeenCalledTimes(2);
    expect(agents.approve.mock.calls[1]).toEqual(["t1", true, "c1"]);
  });

  const question = {
    thread_id: "t1", status: "approval_required", reply: null, cards: [],
    approval: { tool: "place_order", tool_call_id: "c1", preview: { title: "Place this order?", message: "₦4,500" } },
  };
  const chat = () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><LocationProvider><Chat /></LocationProvider></QueryClientProvider>);
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
  };

  it("is asked for again when somebody writes on instead: there is one card, the newest", async () => {
    agents.chat.mockResolvedValueOnce(question);
    agents.chat.mockResolvedValueOnce({ ...question, reply: "Please answer this first:" });
    chat();
    await screen.findByRole("button", { name: "Approve" });
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "And a drink" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("Please answer this first:")).toBeTruthy();
    expect(screen.getAllByRole("button", { name: "Approve" })).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "Report this answer" })).toBeNull(); // these words are ours
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(await screen.findByText("Order placed.")).toBeTruthy();
    expect(agents.approve.mock.calls).toEqual([["t1", true, "c1"]]);
  });

  it("does not come back when Yummy has the answer already, and only its own answer got lost", async () => {
    const known = "Yummy has your answer to this already. Look under Orders, or ask what came of it.";
    agents.chat.mockResolvedValueOnce(question);
    agents.approve.mockRejectedValueOnce(new ApiError(409, "conflict", known));
    chat();
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    expect((await screen.findByRole("alert")).textContent).toBe(known);
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
    expect(screen.getByLabelText<HTMLInputElement>("Message").disabled).toBe(false);
  });
});

describe("Yummy's replies", () => {
  it("show its **bold**, lists and headings as formatting, not as asterisks", () => {
    const reply = "We deliver in **Lagos** and **Enugu**:\n\n*   🍔 **Order Food:** meals\n- 💊 **Pharmacy:** medicines\n\n### Next\nWhat would you like?";
    const { container } = render(<ReplyText text={reply} />);
    expect(container.textContent).not.toContain("*");
    expect(container.textContent).not.toContain("#");
    expect([...container.querySelectorAll("strong")].map((b) => b.textContent)).toEqual(["Lagos", "Enugu", "Order Food:", "Pharmacy:"]);
    expect(container.querySelectorAll("ul > li")).toHaveLength(2);
    expect(screen.getByText("Next").className).toContain("font-bold");
    expect(screen.getByText("What would you like?")).toBeTruthy();
  });

  it("never turns the model's text into HTML", () => {
    const { container } = render(<ReplyText text={'<img src=x onerror="alert(1)"> **<b>hi</b>**'} />);
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("b")).toBeNull();
    expect(container.textContent).toContain('<img src=x onerror="alert(1)">');
  });

  it("leaves a lone ** and sums alone", () => {
    const { container } = render(<ReplyText text="2 ** 3 is 8, and 4 * 5 is 20" />);
    expect(container.textContent).toBe("2 ** 3 is 8, and 4 * 5 is 20");
  });
});
