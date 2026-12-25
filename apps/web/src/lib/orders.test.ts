import { describe, expect, it } from "vitest";
import { codeHint, customerCanCancel } from "./orders";

type O = Parameters<typeof customerCanCancel>[0];
const order = (status: string, extra: Partial<Record<"parcel" | "waybill" | "leg_kind", unknown>> = {}) =>
  ({ status, parcel: null, waybill: null, leg_kind: null, ...extra }) as unknown as O;
const parcel = { size: "small" };

describe("customerCanCancel (same rule as the API and the app)", () => {
  it("allows meals before the shop accepts them, and not after", () => {
    expect(customerCanCancel(order("pending_payment"))).toBe(true);
    expect(customerCanCancel(order("submitted_to_restaurant"))).toBe(true);
    expect(customerCanCancel(order("paid"))).toBe(true); // a scheduled order, waiting for its time
    expect(customerCanCancel(order("accepted"))).toBe(false);
    expect(customerCanCancel(order("preparing"))).toBe(false);
  });

  it("allows a paid same-city package until a rider is assigned", () => {
    expect(customerCanCancel(order("paid", { parcel }))).toBe(true);
    expect(customerCanCancel(order("ready_for_pickup", { parcel }))).toBe(true);
    expect(customerCanCancel(order("rider_assigned", { parcel }))).toBe(false);
    expect(customerCanCancel(order("picked_up", { parcel }))).toBe(false);
  });

  it("allows a waybill until the package is picked up or dropped off", () => {
    expect(customerCanCancel(order("paid", { parcel, waybill: { stage: "awaiting_dropoff" } }))).toBe(true);
    expect(customerCanCancel(order("paid", { parcel, waybill: { stage: "pickup_scheduled" } }))).toBe(true);
    expect(customerCanCancel(order("paid", { parcel, waybill: { stage: "at_origin_hub" } }))).toBe(false);
    expect(customerCanCancel(order("in_transit", { parcel, waybill: { stage: "in_transit" } }))).toBe(false);
  });

  it("never offers it on a waybill's rider job", () => {
    expect(customerCanCancel(order("paid", { parcel, leg_kind: "first_mile" }))).toBe(false);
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
