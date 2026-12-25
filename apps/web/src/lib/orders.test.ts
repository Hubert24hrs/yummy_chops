import type { Order } from "@gudmeal/api-client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { arrival, codeHint, isInProgress, orderSteps, orderTitle, riderNews } from "./orders";

const parcel = { dropoff: { name: "Ngozi Test" } } as Order["parcel"];
const waybill = { recipient: { name: "Obi Test" } } as Order["waybill"];

describe("isInProgress", () => {
  it("is everything that still moves on, also an order nobody has paid for and one the team looks into", () => {
    for (const status of ["draft", "pending_payment", "paid", "in_transit", "delivered", "disputed", "refund_pending"] as const) {
      expect(isInProgress({ status })).toBe(true);
    }
    for (const status of ["completed", "cancelled", "partially_refunded", "refunded"] as const) expect(isInProgress({ status })).toBe(false);
  });
});

describe("orderTitle", () => {
  it("is the shop, or who a package goes to", () => {
    const o = { restaurant_name: "Ofada Hub", parcel: null, waybill: null };
    expect(orderTitle(o)).toBe("Ofada Hub");
    expect(orderTitle({ ...o, parcel })).toBe("Package to Ngozi Test");
    expect(orderTitle({ ...o, parcel, waybill })).toBe("Waybill to Obi Test");
  });
});

describe("orderSteps", () => {
  const steps = (vertical: Order["vertical"], over: Partial<Order> = {}) => orderSteps({ vertical, parcel: null, fulfillment: "delivery", ...over });
  it("speaks of cooking only for food", () => {
    expect(steps("food")).toEqual(["Order placed", "Accepted", "Preparing", "On the way", "Delivered"]);
    for (const shop of ["pharmacy", "beauty", "grocery"] as const) expect(steps(shop)[2]).toBe("Packing");
    expect(steps("market")[2]).toBe("Buying");
  });
  it("has its own words for packages, and for orders the customer collects", () => {
    expect(steps("parcel", { parcel })).toEqual(["Booked", "Rider found", "Heading to pickup", "On the way", "Delivered"]);
    expect(steps("beauty", { fulfillment: "pickup" })).toEqual(["Order placed", "Accepted", "Packing", "Ready", "Collected"]);
  });
});

describe("arrival", () => {
  beforeEach(() => { vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-25T12:30:00Z") }); });
  afterEach(() => { vi.useRealTimers(); });

  const at = (step: number, over: Partial<Order> = {}) => arrival({
    progress: { step, total_steps: 5, label: "" }, fulfillment: "delivery", waybill: null,
    estimated_delivery_at: "2026-12-25T13:20:00Z", promised_delivery_at: "2026-12-25T13:05:00Z", late: false, ...over,
  });

  it("says when it comes, and what was promised only when it comes later", () => {
    expect(at(2)).toEqual({ words: "Arrives about", at: "2:20 PM", was: null });
    expect(at(2, { late: true })).toEqual({ words: "Arrives about", at: "2:20 PM", was: "2:05 PM" });
    expect(at(2, { late: true, promised_delivery_at: undefined })?.was).toBeNull();
    expect(at(4, { estimated_delivery_at: "2026-12-26T13:20:00Z" })?.at).toMatch(/^26 Dec,? 2:20 PM$/);
  });

  it("says nothing before it is paid, once it is there or over, and without a time", () => {
    expect(at(0)).toBeNull();
    expect(at(5)).toBeNull();
    expect(at(-1)).toBeNull();
    expect(at(4, { arrived_at_door_at: "2026-12-25T13:19:00Z" })).toBeNull();
    expect(at(2, { estimated_delivery_at: null })).toBeNull();
    expect(at(1, { waybill })).toBeNull();
  });

  it("is about being ready when the customer collects it, until it is", () => {
    expect(at(2, { fulfillment: "pickup" })?.words).toBe("Ready about");
    expect(at(3, { fulfillment: "pickup" })).toBeNull();
  });
});

describe("riderNews", () => {
  const news = (over: Partial<Order>) => riderNews({
    status: "rider_assigned", parcel: null, restaurant_name: "Ofada Hub", rider_name: null, rider: { name: "Musa Test", phone: null }, ...over,
  });
  it("follows the rider from the shop to the door", () => {
    expect(news({})).toBe("Musa Test is on the way to Ofada Hub");
    expect(news({ arrived_at_shop_at: "2026-12-25T13:00:00Z" })).toBe("Musa Test is at Ofada Hub");
    expect(news({ status: "picked_up" })).toBe("Musa Test is on the way to you");
    expect(news({ status: "in_transit", arrived_at_door_at: "2026-12-25T13:19:00Z" })).toBe("Musa Test is outside");
  });
  it("names the places of a package, which goes to somebody else", () => {
    expect(news({ parcel })).toBe("Musa Test is on the way to the pickup");
    expect(news({ parcel, arrived_at_shop_at: "2026-12-25T13:00:00Z" })).toBe("Musa Test is at the pickup");
    expect(news({ parcel, status: "picked_up" })).toBe("Musa Test is on the way to Ngozi Test");
    expect(news({ parcel, status: "picked_up", arrived_at_door_at: "2026-12-25T13:19:00Z" })).toBe("Musa Test is at the drop-off");
  });
  it("works with an answer from before, which has only a name or nothing", () => {
    expect(news({ rider: undefined, rider_name: "Musa" })).toBe("Musa is on the way to Ofada Hub");
    expect(news({ rider: undefined })).toBe("Your rider is on the way to Ofada Hub");
  });
});

describe("codeHint", () => {
  type H = Parameters<typeof codeHint>[0];
  it("tells the sender of a package to pass the code on: the recipient gives it to the rider", () => {
    const o = { parcel: { dropoff: { name: "Ngozi Test" } }, waybill: null } as unknown as H;
    expect(codeHint(o)).toBe("Send it to Ngozi Test: the rider needs it to complete the delivery. Yummy Chops will never ask for it by phone.");
  });

  it("speaks of the order, not food, for everything else (pharmacy, groceries, beauty)", () => {
    expect(codeHint({ parcel: null, waybill: null } as unknown as H)).toBe(
      "Share it only when you have your order. Yummy Chops will never ask for it by phone.");
  });

  it("names the hub for a waybill collected there", () => {
    const o = { parcel: null, waybill: { last_mile: "collect", recipient: { name: "Obi" }, destination_hub_name: "Enugu hub" } } as unknown as H;
    expect(codeHint(o)).toBe("Send it to Obi: they show it at Enugu hub to collect the package.");
  });
});
