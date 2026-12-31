import { afterEach, describe, expect, it } from "vitest";
import { addressLine, doorFields, doorOf, forgetTyped, forgetTypedAddress, keepTyped, NO_DOOR, typedBefore, type Typed } from "./address";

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

describe("what was typed at checkout", () => {
  const typed: Typed = {
    wanted: "delivery", at: null, choice: "new", choseIn: "Yaba", line1: "12 Test Street", area: { name: "Yaba", city: "lagos", location: { lat: 6.5, lng: 3.3 } },
    picked: null, pin: null, door: NO_DOOR, notes: "Blue gate", notesFor: null, phone: "0803 123 4567", allergies: "", savedAs: null,
  };
  afterEach(() => window.sessionStorage.clear());

  it("is there again for whoever typed it, and for nobody else", () => {
    keepTyped("ada", typed);
    expect(typedBefore("ada")).toEqual(typed);
    expect(typedBefore("bayo")).toEqual({});
    expect(typedBefore(undefined)).toEqual({});
    forgetTyped();
    expect(typedBefore("ada")).toEqual({});
  });

  it("without its address once they have said somewhere else where things go: the rest stays", () => {
    forgetTypedAddress(); // nothing was typed
    expect(typedBefore("ada")).toEqual({});
    keepTyped("ada", typed);
    forgetTypedAddress();
    expect(typedBefore("ada")).toEqual({ wanted: "delivery", at: null, phone: "0803 123 4567", allergies: "" });
    expect(typedBefore("bayo")).toEqual({});
  });

  it("is nothing when it can't be read", () => {
    for (const text of ["no json", "null", "[]"]) {
      window.sessionStorage.setItem("gudmeal.checkout.typed.v1", text);
      forgetTypedAddress();
      expect(typedBefore("ada")).toEqual({});
    }
  });
});
