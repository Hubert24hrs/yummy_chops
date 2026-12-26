import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { takesOrders, whyNoOrders } from "./shop-state";

beforeEach(() => { vi.useFakeTimers({ now: new Date("2026-12-25T17:46:00Z") }); }); // 6:46 PM in Lagos
afterEach(() => { vi.useRealTimers(); });

describe("whether a shop takes orders", () => {
  it("says nothing about a shop that does", () => {
    const shop = { is_open: true, is_accepting_orders: true, paused_until: null, next_opening_at: null };
    expect([takesOrders(shop), whyNoOrders(shop)]).toEqual([true, null]);
  });

  it("says when a shop that makes a pause is back, and never calls it closed", () => {
    // As the server answered on 25 December 2026.
    const paused = { is_open: true, is_accepting_orders: false, paused_until: "2026-12-25T18:16:00.571767Z", next_opening_at: null };
    expect([takesOrders(paused), whyNoOrders(paused)]).toEqual([false, "Not taking orders right now, back at 7:16 PM"]);
    expect(whyNoOrders({ ...paused, paused_until: null })).toBe("Not taking orders right now");
    expect(whyNoOrders({ is_open: true, is_accepting_orders: false })).toBe("Not taking orders right now"); // an answer without the new field
  });

  it("says when a closed shop opens: the time, and the day too when that is not within a day", () => {
    const closed = { is_open: false, is_accepting_orders: true, next_opening_at: "2026-12-26T07:00:00Z" };
    expect([takesOrders(closed), whyNoOrders(closed)]).toEqual([false, "Closed · opens 8:00 AM"]);
    expect(whyNoOrders({ ...closed, next_opening_at: "2026-12-28T07:00:00Z" })).toBe("Closed · opens 28 Dec, 8:00 AM");
    expect(whyNoOrders({ ...closed, next_opening_at: null })).toBe("Closed now");
    // Closed by its hours counts more than a pause.
    expect(whyNoOrders({ ...closed, is_accepting_orders: false, paused_until: "2026-12-25T18:16:00Z" })).toBe("Closed · opens 8:00 AM");
  });
});
