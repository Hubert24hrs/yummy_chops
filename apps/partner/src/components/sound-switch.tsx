import { Toggle } from "@gudmeal/ui";
import { useAwake } from "@/lib/awake";
import type { Sound } from "@/lib/sound";

/** Whether new orders ring here, and what it takes: this page has to stay open. */
export function SoundSwitch({ sound }: { sound: Sound }) {
  const awake = useAwake(sound.on);
  return (
    <div>
      <Toggle checked={sound.on} onChange={sound.turn} label="Sound for new orders" className="min-h-11" />
      {sound.on && <p className="text-xs text-muted">{awake ? "Keep this page open. The screen stays on." : "Keep this page open, and the screen on."}</p>}
    </div>
  );
}
