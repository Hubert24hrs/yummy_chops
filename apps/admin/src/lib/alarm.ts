/** Three short beeps. Browsers only play sound after the page has been clicked once, so this can stay silent on a page
 * nobody has touched yet: the red banner and the page title say the same. */
let audio: AudioContext | null = null;
let waiting = false;

export function soundAlarm(): void {
  try {
    const ctx = (audio ??= new AudioContext());
    const allowed = ctx.resume();
    if (waiting) return; // a silent page beeps once when it may, not all at once for every alarm there was
    waiting = true;
    void allowed.then(() => beep(ctx)).catch(() => undefined).finally(() => { waiting = false; });
  } catch {
    // No sound in this browser: the banner still shows.
  }
}

function beep(ctx: AudioContext): void {
  for (const [i, hz] of [880, 660, 880].entries()) {
    const at = ctx.currentTime + i * 0.28;
    const tone = ctx.createOscillator();
    const volume = ctx.createGain();
    tone.type = "square";
    tone.frequency.value = hz;
    volume.gain.setValueAtTime(0.15, at);
    volume.gain.exponentialRampToValueAtTime(0.001, at + 0.24);
    tone.connect(volume).connect(ctx.destination);
    tone.start(at);
    tone.stop(at + 0.25);
  }
}
