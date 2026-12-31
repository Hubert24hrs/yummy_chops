import type { MyTicket, Order } from "@gudmeal/api-client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { problemsWith, whichThings, written } from "./requests";

const order = (over: object = {}) => ({
  id: "o1", status: "completed", vertical: "food", fulfillment: "delivery", progress: { step: 5, total_steps: 5, label: "Completed" },
  lines: [{ item_id: "jollof", name: "Party Jollof Rice", quantity: 2, selection_labels: [] }], rider: { name: "Musa Test", phone: null, vehicle: null },
  actions: { not_received: false }, ...over,
}) as unknown as Order;
const step = (n: number) => ({ progress: { step: n, total_steps: 5, label: "" } });
const labels = (o: Order | null) => problemsWith(o).map((p) => p.label);

beforeEach(() => { vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-26T12:00:00Z") }); });
afterEach(() => { vi.useRealTimers(); });

describe("what can be wrong with an order", () => {
  it("that is there: everything about its things, the way it came, the money and the people", () => {
    expect(labels(order({ actions: { not_received: true } }))).toEqual([
      "Something is missing", "I got the wrong thing", "Damaged or spilled", "Bad or spoiled food", "Something was replaced", "It came late",
      "I did not receive it", "Payment or refund", "About the rider", "About the shop", "Something else",
    ]);
    expect(labels(order({ status: "partially_refunded" }))).not.toContain("I did not receive it"); // only while the server allows it
  });

  it("on its way: nothing about things that nobody has seen yet", () => {
    expect(labels(order({ status: "in_transit", ...step(3) }))).toEqual(["It is late", "Payment or refund", "About the rider", "About the shop", "Something else"]);
    expect(labels(order({ status: "preparing", rider: null, ...step(2) }))).toEqual(["It is late", "Payment or refund", "About the shop", "Something else"]);
    // It waits for the time that they chose, so it can't be late.
    expect(labels(order({ status: "paid", rider: null, scheduled_for: "2026-12-27T12:00:00Z", ...step(1) }))).not.toContain("It is late");
  });

  it("a package that was booked for later is not late before its time", () => {
    const booked = order({ vertical: "parcel", parcel: { size: "small" }, status: "paid", rider: null, scheduled_for: "2026-12-27T09:00:00Z", ...step(1) });
    expect(labels(booked)).toEqual(["Payment or refund", "Something else"]);
    expect(labels({ ...booked, status: "rider_assigned", ...step(2) })).not.toContain("It is late");
    vi.setSystemTime(new Date("2026-12-27T09:30:00Z"));
    expect(labels(booked)).toContain("It is late");
  });

  it("not paid, called off, or under review", () => {
    expect(labels(order({ status: "pending_payment", rider: null, ...step(0) }))).toEqual(["Payment or refund", "Something else"]);
    expect(labels(order({ status: "refunded", rider: null, ...step(-1) }))).toEqual(["Payment or refund", "About the shop", "Something else"]);
    expect(labels(order({ status: "disputed", ...step(-1) }))).toEqual(["Payment or refund", "About the rider", "About the shop", "Something else"]);
  });

  it("that was collected: nobody brought it", () => {
    expect(labels(order({ fulfillment: "pickup", rider: null }))).toEqual([
      "Something is missing", "I got the wrong thing", "Damaged or spilled", "Bad or spoiled food", "Something was replaced", "Payment or refund", "About the shop", "Something else",
    ]);
  });

  it("from another shop than a restaurant, or a package: in their words", () => {
    expect(labels(order({ vertical: "pharmacy" }))).toContain("Not good, or not fresh");
    expect(labels(order({ vertical: "pharmacy" }))).not.toContain("Bad or spoiled food");
    const parcel = order({ vertical: "parcel", parcel: { size: "small" }, actions: { not_received: true } });
    expect(labels(parcel)).toEqual(["Damaged or spilled", "It came late", "It did not arrive", "Payment or refund", "About the rider", "Something else"]);
    expect(whichThings("damaged", parcel)).toBeNull();
  });

  it("a waybill that has arrived came, although its own steps end at 4", () => {
    const waybill = (over: object) => order({ vertical: "waybill", waybill: { tracking_code: "YCWK7Q2MPX9" }, lines: [], rider: null, ...over });
    expect(labels(waybill({ progress: { step: 4, total_steps: 5, label: "Delivered" }, delivered_at: "2026-12-26T09:00:00Z" }))).toEqual([
      "Damaged or spilled", "It came late", "Payment or refund", "About the rider", "Something else",
    ]);
    expect(labels(waybill({ status: "in_transit", ...step(3) }))).toEqual(["It is late", "Payment or refund", "About the rider", "Something else"]);
  });

  it("some of the money went back: what they got can still be wrong", () => {
    const some = labels(order({ status: "partially_refunded", delivered_at: "2026-12-26T09:00:00Z" }));
    for (const problem of ["Something is missing", "Damaged or spilled", "It came late"]) expect(some).toContain(problem);
    const onItsWayBack = { status: "refund_pending", progress: { step: -1, total_steps: 5, label: "Refund in progress" } };
    expect(labels(order({ ...onItsWayBack, delivered_at: "2026-12-26T09:00:00Z" }))).toContain("Something is missing");
    // They collected this one: nobody delivered it.
    expect(labels(order({ ...onItsWayBack, fulfillment: "pickup", completed_at: "2026-12-26T09:00:00Z" }))).toContain("Something is missing");
    expect(labels(order(onItsWayBack))).not.toContain("Something is missing"); // called off before it came
  });

  it("without an order: only what needs none", () => {
    expect(labels(null)).toEqual(["Payment or refund", "About the rider", "About the shop", "My account", "Something else"]);
    expect(whichThings("missing_item", null)).toBeNull();
  });

  it("an answer from before the reliable orders still has its problems", () => {
    expect(labels(order({ actions: undefined, rider: undefined, rider_name: null, vertical: undefined }))).toContain("Bad or spoiled food");
  });

  it("asks for the things only when it is about things", () => {
    expect(whichThings("missing_item", order())).toBe("What is missing?");
    expect(whichThings("wrong_order", order())).toBe("Which things are wrong?");
    expect(whichThings("late_delivery", order())).toBeNull();
    expect(whichThings("missing_item", order({ lines: [] }))).toBeNull();
  });
});

describe("what was written in a request", () => {
  const base = { resolution: "Your money is back.", updated_at: "2026-12-25T18:00:00Z" } as MyTicket;
  it("is the conversation, or in an answer from before the last thing that we said", () => {
    const messages = [{ at: "2026-12-25T17:00:00Z", from: "team" as const, text: "Sorry!" }];
    expect(written({ ...base, messages })).toBe(messages);
    expect(written(base)).toEqual([{ at: "2026-12-25T18:00:00Z", from: "team", text: "Your money is back." }]);
    expect(written({ ...base, resolution: null })).toEqual([]);
  });
});
