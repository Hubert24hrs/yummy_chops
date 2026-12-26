import { ApiError } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

/** `GET /v1/admin/config/operations` (ADR-0040): the parts that every server has, then those of the later ones. */
const LIMITS = {
  shops: { accept_seconds: null as number | null, accept_alert_percent: 50, prep_late_minutes: 10, more_time_max_minutes: 60, rejections_per_day: 3, late_orders_per_week: 5 },
  riders: {
    call_lead_minutes: 15 as number | null, pickup_needs_ready: true, pickup_code: false, no_rider_minutes: 10, to_shop_minutes: 25, release_after_minutes: 10,
    release_automatically: true, silent_minutes: 10, dropped_jobs_per_week: 3,
  },
  delivery: { late_minutes: 15, tell_customer_minutes: 10, almost_there_minutes: 3, no_rider_choice_minutes: 30 },
  cancellations: { free_minutes_after_accept: 0, dispute_hours: 48 },
};
const LATER = {
  changes: { answer_minutes: 8 },
  support: {
    first_answer_minutes: { urgent: 15, high: 120, normal: 1440, low: 2880 }, solve_hours: { urgent: 4, high: 24, normal: 72, low: 120 }, reopen_days: 7,
  },
  reliability: {
    days: 30, min_orders: 10, late_tolerance_minutes: 5, weights: { accepting: 30, keeping: 20, on_time: 20, correct: 20, rating: 10 }, affects_listing: false, low_score: 60,
  },
};
const defaults = { ...LIMITS, shops: { ...LIMITS.shops, accept_seconds: 480 } };
/** What this card does not know goes back as it came. */
const DOCUMENT = { version: 2, ...LIMITS, ...LATER, later_still: { some_minutes: 4 }, defaults: { ...defaults, ...LATER } };
let stored: object = DOCUMENT;
let permissions: string[] = [];
const api = {
  me: { get: vi.fn(async () => ({ permissions })) },
  admin: {
    operationsConfig: vi.fn(async () => stored),
    saveOperationsConfig: vi.fn(async (config: object) => ({ ...config, version: 3 })),
    pricing: vi.fn(async () => ({})),
    flags: vi.fn(async () => ({})),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));

const { OperationsCard } = await import("./operations-card");
const { default: ConfigPage } = await import("./page");
const client = () => new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
async function show() {
  const qc = client();
  render(<QueryClientProvider client={qc}><OperationsCard /></QueryClientProvider>);
  await screen.findByText("Order watch, shops and riders");
  await waitFor(() => expect(api.me.get).toHaveBeenCalled());
  return qc;
}
const ACCEPT = "Time to answer a new order (minutes)";
const LATE = "Tell the team when an order is later than promised by (minutes)";
const field = (label: string) => screen.getByLabelText<HTMLInputElement>(label);
const type = (label: string, value: string) => fireEvent.change(field(label), { target: { value } });
const save = () => screen.getByRole<HTMLButtonElement>("button", { name: "Save these settings" });

beforeEach(() => { stored = DOCUMENT; permissions = ["config:read", "config:write"]; });
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("the settings for running orders", () => {
  it("show every limit with its unit, and which value of the server counts where none is saved", async () => {
    await show();
    expect(screen.getAllByRole("spinbutton")).toHaveLength(37);
    expect(screen.getAllByRole("switch")).toHaveLength(4);
    expect(screen.getAllByRole("group").map((group) => group.querySelector("legend")?.textContent)).toEqual([
      "Shops", "Riders", "Delivery", "Cancelling", "Something is sold out", "Support", "How shops are doing",
    ]);
    expect(field(ACCEPT).value).toBe("");
    expect(screen.getByText("Empty: the server's own value counts, now 8 minutes.")).toBeTruthy();
    expect(field("Call a rider this long before the order is ready (minutes)").value).toBe("15");
    expect(screen.getByText("Leave it empty to use the server's own value. 999: as soon as the shop accepts.")).toBeTruthy();
    expect(field("Tell the team when this much of that time is over (%)").value).toBe("50");
    expect(field("How long customers can say that an order never arrived (hours)").value).toBe("48");
    expect(field("Time for the customer to choose what we do (minutes)").value).toBe("8");
    expect(field("Answer a request of high priority within (minutes)").value).toBe("120");
    expect(field("Solve a request of high priority within (hours)").value).toBe("24");
    expect(field("How long people can open a solved request again (days)").value).toBe("7");
    expect(field("Orders a shop needs before it has a score").value).toBe("10");
    expect(field("Weight: it does not call them off later").value).toBe("20");
    expect(screen.getAllByRole<HTMLInputElement>("switch").map((s) => s.checked)).toEqual([true, true, false, false]);
    expect((await screen.findByRole<HTMLButtonElement>("button", { name: "Save these settings" })).disabled).toBe(true); // nothing was changed
  });

  it("are saved once, as a whole document in which only the changes are new", async () => {
    await show();
    await waitFor(() => expect(field(ACCEPT).matches(":disabled")).toBe(false));
    type(ACCEPT, "1.5");
    type("Call a rider this long before the order is ready (minutes)", "");
    type(LATE, "20");
    fireEvent.click(screen.getByRole("switch", { name: "Riders need the code from the shop's order card to collect an order" }));
    const button = save();
    fireEvent.click(button);
    fireEvent.click(button);
    expect((await screen.findByText("Saved as version 3.")).getAttribute("role")).toBe("status");
    expect(api.admin.saveOperationsConfig).toHaveBeenCalledTimes(1);
    expect(api.admin.saveOperationsConfig.mock.calls[0]![0]).toEqual({
      ...DOCUMENT, shops: { ...LIMITS.shops, accept_seconds: 90 }, riders: { ...LIMITS.riders, call_lead_minutes: null, pickup_code: true },
      delivery: { ...LIMITS.delivery, late_minutes: 20 },
    });
    expect(screen.getByText(/Version 3\./)).toBeTruthy();
    expect(field(ACCEPT).value).toBe("1.5");
    expect(save().disabled).toBe(true);
    type(LATE, "25");
    expect(screen.queryByText("Saved as version 3.")).toBeNull();
  });

  it("keep what stands next to a change: the server would put its own value there again", async () => {
    stored = { ...DOCUMENT, support: { ...LATER.support, solve_hours: { urgent: 2, high: 12, normal: 48, low: 96 } } };
    await show();
    await waitFor(() => expect(field(LATE).matches(":disabled")).toBe(false));
    type("Solve a normal request within (hours)", "36");
    type("Weight: the stars from customers", "0");
    fireEvent.click(screen.getByRole("switch", { name: "Shops with a low score come after others that are as near" }));
    type("Time for the customer to choose what we do (minutes)", "5");
    fireEvent.click(save());
    expect(await screen.findByText("Saved as version 3.")).toBeTruthy();
    expect(api.admin.saveOperationsConfig.mock.calls[0]![0]).toEqual({
      ...DOCUMENT, changes: { answer_minutes: 5 },
      support: { ...LATER.support, solve_hours: { urgent: 2, high: 12, normal: 36, low: 96 } },
      reliability: { ...LATER.reliability, weights: { ...LATER.reliability.weights, rating: 0 }, affects_listing: true },
    });
  });

  it("can't give more time to what is more urgent, and say which times they mean", async () => {
    await show();
    await waitFor(() => expect(field(LATE).matches(":disabled")).toBe(false));
    const [answered, solved] = ["What is more urgent can't have more time for our answer.", "What is more urgent can't have more time to be solved."];
    type("Answer an urgent request within (minutes)", "121");
    expect(screen.getByText(answered).getAttribute("role")).toBe("alert");
    expect(save().disabled).toBe(true);
    type("Answer a request of high priority within (minutes)", "121"); // the same time is fine
    expect(screen.queryByText(answered)).toBeNull();
    expect(save().disabled).toBe(false);
    type("Solve a request of low priority within (hours)", "71");
    expect(screen.getByText(solved)).toBeTruthy();
    expect(save().disabled).toBe(true);
    type("Solve a request of low priority within (hours)", ""); // one that is empty is wrong by itself
    expect(screen.queryByText(solved)).toBeNull();
    expect(screen.getByText("Enter a whole number from 1 to 20160.")).toBeTruthy();
    expect(save().disabled).toBe(true);
    expect(api.admin.saveOperationsConfig).not.toHaveBeenCalled();
  });

  it("need one part of the score that counts", async () => {
    await show();
    await waitFor(() => expect(field(LATE).matches(":disabled")).toBe(false));
    const weights = ["it takes the orders it gets", "it does not call them off later", "it is ready in time", "nothing is missing or wrong", "the stars from customers"];
    const none = "At least one weight has to be more than 0.";
    for (const what of weights) {
      expect(screen.queryByText(none)).toBeNull();
      type(`Weight: ${what}`, "0");
    }
    expect(screen.getByText(none).getAttribute("role")).toBe("alert");
    expect(save().disabled).toBe(true);
    type("Weight: it is ready in time", "1");
    expect(screen.queryByText(none)).toBeNull();
    expect(save().disabled).toBe(false);
  });

  it("show only what an older server knows, and send it nothing else", async () => {
    stored = { version: 2, ...LIMITS, support: { reopen_days: 7 }, reliability: { days: 30, weights: { accepting: 30 } }, defaults };
    await show();
    await waitFor(() => expect(field(LATE).matches(":disabled")).toBe(false));
    expect(screen.queryByText("Something is sold out")).toBeNull();
    expect(screen.getAllByRole("spinbutton")).toHaveLength(21);
    expect(screen.getAllByRole("switch")).toHaveLength(3);
    type("How long people can open a solved request again (days)", "14");
    fireEvent.click(save());
    expect(await screen.findByText("Saved as version 3.")).toBeTruthy();
    expect(api.admin.saveOperationsConfig.mock.calls[0]![0]).toEqual({ ...stored, support: { reopen_days: 14 } });
  });

  it("have the limit for orders that nobody collects, where the server knows it", async () => {
    stored = { ...DOCUMENT, delivery: { ...LIMITS.delivery, ...{ not_collected_minutes: 60 } } };
    await show();
    const label = "Tell the team when an order to collect is not collected within (minutes)";
    await waitFor(() => expect(field(label).matches(":disabled")).toBe(false));
    expect(field(label).value).toBe("60");
    type(label, "5");
    expect(screen.getByText("Enter a whole number from 10 to 1440.")).toBeTruthy();
    type(label, "90");
    fireEvent.click(save());
    await waitFor(() => expect(api.admin.saveOperationsConfig).toHaveBeenCalledWith(expect.objectContaining({ delivery: { ...LIMITS.delivery, not_collected_minutes: 90 } })));
  });

  it("can't give customers less time than our refund policy promises, and say why", async () => {
    await show();
    const label = "How long customers can say that an order never arrived (hours)";
    await waitFor(() => expect(field(label).matches(":disabled")).toBe(false));
    expect(screen.getByText("Our refund policy promises 48 hours.")).toBeTruthy();
    type(label, "47");
    expect(screen.getByText("Enter a whole number from 48 to 720.")).toBeTruthy();
    expect(save().disabled).toBe(true);
    type(label, "72");
    fireEvent.click(save());
    await waitFor(() => expect(api.admin.saveOperationsConfig).toHaveBeenCalledWith(expect.objectContaining({ cancellations: { free_minutes_after_accept: 0, dispute_hours: 72 } })));
  });

  it("can't be saved with a number the server would refuse, or without one it needs", async () => {
    await show();
    await waitFor(() => expect(field(LATE).matches(":disabled")).toBe(false));
    for (const [label, value, problem] of [
      [LATE, "", "Enter a whole number from 0 to 240."], [LATE, "241", "Enter a whole number from 0 to 240."], [LATE, "1.5", "Enter a whole number from 0 to 240."],
      [ACCEPT, "0.5", "Enter a number from 1 to 60, or nothing."], [ACCEPT, "61", "Enter a number from 1 to 60, or nothing."],
    ] as const) {
      type(label, value);
      expect(screen.getByText(problem)).toBeTruthy();
      expect(field(label).getAttribute("aria-invalid")).toBe("true");
      expect(save().disabled).toBe(true);
      type(label, label === LATE ? "0" : "");
      expect(screen.queryByText(problem)).toBeNull();
      expect(save().disabled).toBe(false);
    }
    fireEvent.click(save());
    await waitFor(() => expect(api.admin.saveOperationsConfig).toHaveBeenCalledWith(expect.objectContaining({
      shops: LIMITS.shops, delivery: { ...LIMITS.delivery, late_minutes: 0 },
    })));
  });

  it("are not mixed with a colleague's: who saves second hears it, and loads them again", async () => {
    const qc = await show();
    await waitFor(() => expect(field(LATE).matches(":disabled")).toBe(false));
    type(LATE, "20");
    stored = { ...DOCUMENT, version: 3, shops: { ...LIMITS.shops, prep_late_minutes: 5 } };
    await act(async () => {
      await qc.refetchQueries({ queryKey: ["operations-config"] });
      await new Promise((done) => setTimeout(done, 20)); // the page has the new answer now
    });
    expect(field("Tell the team when an order is not ready this long after its time (minutes)").value).toBe("10");
    api.admin.saveOperationsConfig.mockRejectedValueOnce(new ApiError(409, "version_conflict", "Someone else changed these settings. Load them again.", { your_version: 2, current_version: 3 }));
    fireEvent.click(save());
    expect(await screen.findByText("Someone else changed these settings. Load them again.")).toBeTruthy();
    expect(api.admin.saveOperationsConfig).toHaveBeenCalledWith(expect.objectContaining({ version: 2 }));
    expect(field(LATE).value).toBe("20");
    expect(save().disabled).toBe(true);
    api.admin.operationsConfig.mockRejectedValueOnce(new ApiError(503, "unavailable", "The server is busy"));
    fireEvent.click(screen.getByRole("button", { name: "Load them again" }));
    expect(await screen.findByText("The server is busy")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.queryByText("The server is busy")).toBeNull());
    expect(field("Tell the team when an order is not ready this long after its time (minutes)").value).toBe("5");
    expect(field(LATE).value).toBe("15");
    expect(screen.queryByText("Someone else changed these settings. Load them again.")).toBeNull();
    expect(screen.getByText(/Version 3\./)).toBeTruthy();
  });

  it("stay as typed when saving fails", async () => {
    await show();
    await waitFor(() => expect(field(LATE).matches(":disabled")).toBe(false));
    type(LATE, "20");
    api.admin.saveOperationsConfig.mockRejectedValueOnce(new ApiError(503, "unavailable", "The server is busy"));
    fireEvent.click(save());
    expect(await screen.findByText("The server is busy")).toBeTruthy();
    expect(field(LATE).value).toBe("20");
    fireEvent.click(save());
    expect(await screen.findByText("Saved as version 3.")).toBeTruthy();
  });

  it("can only be read by a role that may not change them", async () => {
    permissions = ["config:read"];
    await show();
    await waitFor(() => expect(screen.getByText(/Only an administrator can change it\./)).toBeTruthy());
    expect(screen.getAllByRole("spinbutton").every((input) => input.matches(":disabled"))).toBe(true);
    expect(screen.getAllByRole("switch").every((input) => input.matches(":disabled"))).toBe(true);
    expect(screen.queryByRole("button", { name: "Save these settings" })).toBeNull();
  });

  it("can be asked for again when they could not be read", async () => {
    api.admin.operationsConfig.mockRejectedValueOnce(new ApiError(503, "unavailable", "The server is busy"));
    render(<QueryClientProvider client={client()}><OperationsCard /></QueryClientProvider>);
    expect(await screen.findByText("The server is busy")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Order watch, shops and riders")).toBeTruthy();
  });

  it("are on a page that says so when the prices could not be read", async () => {
    api.admin.pricing.mockRejectedValueOnce(new ApiError(503, "unavailable", "The server is busy"));
    render(<QueryClientProvider client={client()}><ConfigPage /></QueryClientProvider>);
    expect(await screen.findByText("The server is busy")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
  });
});
