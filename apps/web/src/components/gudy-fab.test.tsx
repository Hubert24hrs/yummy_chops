import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

let path = "/";
vi.mock("next/navigation", () => ({ usePathname: () => path, useRouter: () => ({ push: vi.fn() }) }));

const { GudyFab } = await import("./gudy-fab");

const button = () => screen.queryByRole("button", { name: /Chat with Yummy/ });
const bubble = () => screen.queryByText("Hi, I’m Yummy!");

beforeEach(() => {
  path = "/";
  window.sessionStorage.clear();
  vi.useFakeTimers();
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("the round Yummy button", () => {
  it("says hello on Home, once in a visit, for six seconds", () => {
    render(<GudyFab />);
    expect(bubble()).toBeTruthy();
    act(() => { vi.advanceTimersByTime(6000); });
    expect(bubble()).toBeNull();
    cleanup();
    render(<GudyFab />); // loaded again
    expect(button()).toBeTruthy();
    expect(bubble()).toBeNull();
    cleanup();

    // Another page within the six seconds: it does not come along, and not back.
    window.sessionStorage.clear();
    const { rerender } = render(<GudyFab />);
    expect(bubble()).toBeTruthy();
    for (const next of ["/orders", "/"]) {
      path = next;
      rerender(<GudyFab />);
      expect(button()).toBeTruthy();
      expect(bubble()).toBeNull();
    }
  });

  it("says nothing on the first page of a visit when that is not Home, nor when it can't know", () => {
    path = "/orders";
    render(<GudyFab />);
    expect(bubble()).toBeNull();
    cleanup();
    path = "/";
    vi.stubGlobal("sessionStorage", { getItem: () => { throw new Error("blocked"); } });
    render(<GudyFab />);
    expect(button()).toBeTruthy();
    expect(bubble()).toBeNull();
  });

  it("is not there where it would lie on the page's own bar or main button", () => {
    for (const [at, there] of [
      ["/send", false], ["/restaurants/jollof-junction", false], ["/cart", false], ["/checkout", false], ["/checkout/callback", false],
      ["/assistant", false], ["/restaurants", true], ["/orders/o1", true], ["/account", true],
    ] as const) {
      path = at;
      render(<GudyFab />);
      expect(Boolean(button()), at).toBe(there);
      cleanup();
    }
  });
});
