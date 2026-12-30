import type { PromoBadge } from "@gudmeal/api-client";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { OfferLine, OfferTag } from "./offer";

const shop = { id: "r-jj", name: "Jollof Junction" };
const jollof: PromoBadge = { code: "JOLLOF20", label: "20% off, up to ₦2,000" };
const words = () => document.querySelector("p")!.textContent;

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("an offer on a shop's card", () => {
  it("has the code that it needs with it", () => {
    render(<OfferTag offer={jollof} />);
    expect(screen.getByText("20% off, up to ₦2,000")).toBeTruthy();
    expect(screen.getByText("Code: JOLLOF20")).toBeTruthy();
  });

  it("says a code only once when that is all there is", () => {
    const { container } = render(<OfferTag offer={{ code: "WELCOME", label: "WELCOME" }} />);
    expect(container.textContent).toBe("Code: WELCOME");
  });
});

describe("an offer in full", () => {
  it.each([
    ["20% off, up to ₦2,000", "20% off, up to ₦2,000. Type JOLLOF20 at checkout."],
    ["20% off, up to ₦2,000.", "20% off, up to ₦2,000. Type JOLLOF20 at checkout."],
    ["JOLLOF20", "Type JOLLOF20 at checkout."],
  ])("%s", (label, sentence) => {
    render(<OfferLine shop={shop} offer={{ ...jollof, label }} />);
    expect(words()).toBe(sentence);
  });

  it("says from which amount it counts", () => {
    render(<OfferLine shop={shop} offer={{ ...jollof, min_subtotal_kobo: 300_000 }} />);
    expect(words()).toBe("20% off, up to ₦2,000. Type JOLLOF20 at checkout. It works on orders of ₦3,000 or more, before delivery and fees.");
  });

  it("leads to its shop, but not from the shop's own page", () => {
    const { rerender } = render(<OfferLine shop={shop} offer={jollof} />);
    expect(screen.getByRole("link", { name: "Jollof Junction" }).getAttribute("href")).toBe("/restaurants/r-jj");
    rerender(<OfferLine shop={shop} offer={jollof} here />);
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("copies the code alone", async () => {
    const writeText = vi.fn(async () => {});
    vi.stubGlobal("navigator", { ...window.navigator, clipboard: { writeText } });
    render(<OfferLine shop={shop} offer={jollof} here />);
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Copy code" })); });
    expect(writeText).toHaveBeenCalledWith("JOLLOF20");
  });
});
