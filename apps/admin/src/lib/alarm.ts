/** Three short beeps. Browsers only play sound after the page has been clicked once, so this can stay silent on a page
 * nobody has touched yet: the red banner and the page title say the same. */
let audio: AudioContext | null = null;

export function soundAlarm(): void {
  try {
    audio ??= new AudioContext();
    void audio.resume();
    for (const [i, hz] of [880, 660, 880].entries()) {
      const at = audio.currentTime + i * 0.28;
      const tone = audio.createOscillator();
      const volume = audio.createGain();
      tone.type = "square";
      tone.frequency.value = hz;
      volume.gain.setValueAtTime(0.15, at);
      volume.gain.exponentialRampToValueAtTime(0.001, at + 0.24);
      tone.connect(volume).connect(audio.destination);
      tone.start(at);
      tone.stop(at + 0.25);
    }
  } catch {
    // No sound in this browser: the banner still shows.
  }
}
