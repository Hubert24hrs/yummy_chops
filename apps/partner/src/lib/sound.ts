import { useEffect, useState } from "react";
import { useStored } from "./stored";

/** Rising for an order that came in, falling for one that was cancelled: the kitchen hears which of the two it is. */
const TONES = { order: [660, 880, 1100, 660, 880, 1100], cancelled: [660, 440, 330] };
/** A browser that lets the page play may need a moment to say so. */
const SAYS_SO_WITHIN = 1000;
const TOUCHES = ["click", "touchend", "keydown"] as const;

/** One sound output for the whole site: browsers allow only a few. */
let audio: AudioContext | null = null;

function output(): AudioContext | null {
  try {
    return (audio ??= new AudioContext());
  } catch {
    return null; // a browser without sound: the title and the notes on the page say the same
  }
}

/** Only while the page is `playing` (below): a silent page's clock stands still, and what is put on it then would all
 * sound at once later. */
export function ring(what: keyof typeof TONES): void {
  const ctx = output();
  if (!ctx) return;
  TONES[what].forEach((hz, i) => {
    const at = ctx.currentTime + i * 0.3;
    const tone = ctx.createOscillator();
    const volume = ctx.createGain();
    tone.type = "square";
    tone.frequency.value = hz;
    volume.gain.setValueAtTime(0.5, at);
    volume.gain.exponentialRampToValueAtTime(0.001, at + 0.28);
    tone.connect(volume).connect(ctx.destination);
    tone.start(at);
    tone.stop(at + 0.29);
  });
}

/** Browsers play nothing before somebody has touched the page. Works only while they do. */
export function allowSound(): void {
  const ctx = output();
  if (ctx && ctx.state !== "running") void ctx.resume().catch(() => undefined);
}

/** The switch for the sound, kept on this device, and what the browser makes of it: `playing`, or `blocked` until somebody
 * touches the page. */
export function useSound() {
  const [on, turn] = useStored("gudmeal.partner-sound.v1", true);
  const [state, setState] = useState<"starting" | "playing" | "blocked">("starting");
  useEffect(() => {
    const ctx = on ? output() : null;
    if (!ctx) return;
    const look = () => setState(ctx.state === "running" ? "playing" : "blocked");
    if (ctx.state === "running") look();
    ctx.addEventListener("statechange", look);
    const later = setTimeout(look, SAYS_SO_WITHIN);
    for (const touch of TOUCHES) document.addEventListener(touch, allowSound, true);
    return () => {
      ctx.removeEventListener("statechange", look);
      clearTimeout(later);
      for (const touch of TOUCHES) document.removeEventListener(touch, allowSound, true);
    };
  }, [on]);
  return { on, turn, playing: on && state === "playing", blocked: on && state === "blocked" };
}

export type Sound = ReturnType<typeof useSound>;
