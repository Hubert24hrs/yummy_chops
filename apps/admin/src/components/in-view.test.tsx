import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { InView } from "./in-view";

const original = Element.prototype.scrollIntoView; // jsdom has none
afterEach(() => {
  cleanup();
  Element.prototype.scrollIntoView = original;
});

it("shows an answer and goes away again, also in browsers whose scrollIntoView returns a promise, as Chrome's does", () => {
  const seen = vi.fn(() => Promise.resolve());
  Element.prototype.scrollIntoView = seen as unknown as typeof original;
  const page = (answer: string | null) => <main>{answer && <InView>{answer}</InView>}<button>Next step</button></main>;
  const view = render(page("Too much"));
  expect(seen).toHaveBeenCalledTimes(1);
  view.rerender(page(null)); // the next step takes the answer away: the page stays
  expect(screen.queryByText("Too much")).toBeNull();
  expect(screen.getByRole("button", { name: "Next step" })).toBeTruthy();
});
