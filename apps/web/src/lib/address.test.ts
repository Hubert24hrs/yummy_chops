import { describe, expect, it } from "vitest";
import { addressLine, doorFields, doorOf, NO_DOOR } from "./address";

describe("an address", () => {
  it("is read from the house to the area, with only what is there", () => {
    const a = { line1: "12 Test Street", area: "Lekki Phase 1" };
    expect(addressLine(a)).toBe("12 Test Street, Lekki Phase 1");
    expect(addressLine({ ...a, estate: "Friends Colony Estate", building: "Block C, flat 4" })).toBe("Block C, flat 4, 12 Test Street, Friends Colony Estate, Lekki Phase 1");
    expect(addressLine({ line1: "12 Test Street", area: null, estate: null, building: null })).toBe("12 Test Street");
  });

  it("does not say the area or the estate twice when the search wrote it into the street", () => {
    expect(addressLine({ line1: "12 Test Street, lekki phase 1, Lagos", area: "Lekki Phase 1", estate: "Test Estate" })).toBe("12 Test Street, lekki phase 1, Lagos, Test Estate");
    expect(addressLine({ line1: "Lekki Phase 1 Road 5", area: "Lekki Phase 1" })).toBe("Lekki Phase 1 Road 5, Lekki Phase 1");
  });

  it("sends nothing for a field that is empty, and can be typed on from what was saved", () => {
    expect(doorFields(NO_DOOR)).toEqual({ estate: null, building: null, gate: null });
    expect(doorFields({ estate: " Test Estate ", building: " ", gate: "Gate 2" })).toEqual({ estate: "Test Estate", building: null, gate: "Gate 2" });
    expect(doorOf({ estate: "Test Estate", building: null })).toEqual({ estate: "Test Estate", building: "", gate: "" });
    expect(doorOf(null)).toEqual(NO_DOOR);
  });
});
