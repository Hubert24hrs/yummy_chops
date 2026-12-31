import { formatDateTime } from "@gudmeal/api-client";
import { describe, expect, it } from "vitest";
import { fromLagosField, lagosField } from "./schedule";

describe("a date-and-time field", () => {
  it("is in Nigerian time, wherever the device is", () => {
    const at = Date.parse("2026-12-24T17:30:00Z");
    expect(lagosField(at)).toBe("2026-12-24T18:30");
    expect(fromLagosField("2026-12-24T18:30")).toBe(at);
    expect(formatDateTime(new Date(at).toISOString())).toBe("24 Dec, 6:30 PM"); // the same time as the page says
  });

  it("goes over midnight, and knows when nothing was picked", () => {
    expect(lagosField(Date.parse("2026-12-31T23:15:00Z"))).toBe("2027-01-01T00:15");
    expect(new Date(fromLagosField("2027-01-01T00:15")).toISOString()).toBe("2026-12-31T23:15:00.000Z");
    expect(fromLagosField("")).toBeNaN();
  });
});
