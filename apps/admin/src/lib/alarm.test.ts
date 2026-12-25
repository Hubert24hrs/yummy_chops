import { beforeEach, describe, expect, it, vi } from "vitest";

/** The computer's sound output, which a browser may keep silent until somebody touches the page. */
class FakeAudio {
  static allowed = true;
  static waiting: (() => void)[] = [];
  static beeps: number[] = [];
  static made = 0;
  currentTime = 0;
  destination = {};
  constructor() { FakeAudio.made += 1; }
  resume() {
    return new Promise<void>((done) => {
      FakeAudio.waiting.push(done);
      if (FakeAudio.allowed) FakeAudio.touch();
    });
  }
  static touch() { for (const done of FakeAudio.waiting.splice(0)) done(); }
  createOscillator() {
    const tone = { type: "", frequency: { value: 0 }, connect: (to: unknown) => to, start: () => { FakeAudio.beeps.push(tone.frequency.value); }, stop() {} };
    return tone;
  }
  createGain() { return { gain: { setValueAtTime() {}, exponentialRampToValueAtTime() {} }, connect: (to: unknown) => to }; }
}
const settled = () => new Promise((done) => setTimeout(done, 0));

let soundAlarm: () => void;
beforeEach(async () => {
  vi.stubGlobal("AudioContext", FakeAudio);
  Object.assign(FakeAudio, { allowed: true, waiting: [], beeps: [], made: 0 });
  vi.resetModules();
  ({ soundAlarm } = await import("./alarm"));
});

describe("the alarm of the Command Centre", () => {
  it("beeps three times for each alarm, through one sound output", async () => {
    soundAlarm();
    await settled();
    soundAlarm();
    await settled();
    expect(FakeAudio.beeps).toEqual([880, 660, 880, 880, 660, 880]);
    expect(FakeAudio.made).toBe(1);
  });

  it("beeps once when a silent page is touched, not once for every alarm there was", async () => {
    FakeAudio.allowed = false;
    for (let i = 0; i < 20; i += 1) soundAlarm();
    await settled();
    expect(FakeAudio.beeps).toEqual([]);
    FakeAudio.allowed = true;
    soundAlarm();
    await settled();
    expect(FakeAudio.beeps).toEqual([880, 660, 880]);
    soundAlarm();
    await settled();
    expect(FakeAudio.beeps).toHaveLength(6);
  });

  it("does nothing where there is no sound", () => {
    vi.stubGlobal("AudioContext", undefined);
    expect(soundAlarm).not.toThrow();
  });
});
