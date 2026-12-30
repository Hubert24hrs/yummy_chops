import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SoundSwitch } from "@/components/sound-switch";
import type { Sound } from "./sound";

/** What a browser gives to a page that wants the screen to stay on. */
class Lock extends EventTarget {
  static all: Lock[] = [];
  released = false;
  constructor() { super(); Lock.all.push(this); }
  async release() {
    this.released = true;
    this.dispatchEvent(new Event("release"));
  }
}
const held = () => Lock.all.filter((lock) => !lock.released).length;
const browser = (request?: () => Promise<Lock>) => vi.stubGlobal("navigator", request ? { wakeLock: { request } } : {});
const sound = (on: boolean) => ({ on, turn: vi.fn(), playing: on, blocked: false }) as unknown as Sound;
const show = async (on = true) => {
  let view!: ReturnType<typeof render>;
  await act(async () => { view = render(<SoundSwitch sound={sound(on)} />); });
  return { turn: (to: boolean) => act(async () => view.rerender(<SoundSwitch sound={sound(to)} />)), close: view.unmount };
};
const goes = (state: "visible" | "hidden") => act(async () => {
  Object.defineProperty(document, "visibilityState", { value: state, configurable: true });
  if (state === "hidden") for (const lock of Lock.all) if (!lock.released) void lock.release(); // as a browser does it
  document.dispatchEvent(new Event("visibilitychange"));
});

afterEach(() => {
  cleanup();
  Lock.all = [];
  Object.defineProperty(document, "visibilityState", { value: "visible", configurable: true });
  vi.unstubAllGlobals();
});

describe("a page that rings for new orders", () => {
  it("keeps the screen on while its sound is on, and says that it has to stay open", async () => {
    browser(async () => new Lock());
    const page = await show();
    expect(screen.getByText("Keep this page open. The screen stays on.")).toBeTruthy();
    expect(held()).toBe(1);
    await page.turn(false);
    expect(held()).toBe(0);
    expect(screen.queryByText(/Keep this page open/)).toBeNull();
    await page.turn(true);
    expect(held()).toBe(1);
    page.close();
    expect(held()).toBe(0);
  });

  it("does so again when somebody comes back to it from another tab", async () => {
    browser(async () => new Lock());
    await show();
    await goes("hidden");
    expect(held()).toBe(0);
    await goes("visible");
    expect(held()).toBe(1);
    expect(screen.getByText("Keep this page open. The screen stays on.")).toBeTruthy();
  });

  it.each([
    ["can't do it", undefined],
    ["refuses, to save the battery", async () => { throw new DOMException("no", "NotAllowedError"); }],
  ])("asks to keep the screen on when the browser %s", async (_why, request) => {
    browser(request as (() => Promise<Lock>) | undefined);
    await show();
    expect(screen.getByText("Keep this page open, and the screen on.")).toBeTruthy();
  });
});
