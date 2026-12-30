import { cleanup, render } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import * as drawings from "./illustrations";

afterEach(cleanup);

it("the same drawing twice on a page: each one takes its colours from itself", () => {
  // The robot in the header is hidden on a phone, and the one on the round button had lost its brown disc to it.
  for (const Art of Object.values(drawings)) {
    const { container } = render(<><Art /><Art /></>);
    const ids = [...container.querySelectorAll("[id]")].map((el) => el.id);
    expect(ids.length).toBeGreaterThan(0);
    expect(new Set(ids).size).toBe(ids.length);
    for (const svg of container.querySelectorAll("svg")) {
      const used = [...svg.innerHTML.matchAll(/url\(#([^)]*)\)/g)].map((m) => m[1]!);
      expect(used.length).toBeGreaterThan(0);
      for (const id of used) {
        expect(id).toMatch(/^[\w-]+$/);
        expect(svg.querySelector(`#${id}`)).not.toBeNull();
      }
    }
    cleanup();
  }
});
