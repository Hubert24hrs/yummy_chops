"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { GudyArt } from "./illustrations";

const SIZE = 62;
/** Set once Yummy has said hello in this visit: not again on every page. */
const GREETED_KEY = "gudmeal.yummy-greeted.v1";
/** The chat itself, and pages with a bar or their main button at the bottom: this one would lie on it. */
const NO_ROOM = /^\/(assistant|cart|checkout|send|restaurants\/[^/]+)(\/|$)/;

/** Floating, draggable Yummy button (snaps to the nearest side). Opens the assistant on click. */
export function GudyFab() {
  const router = useRouter();
  const path = usePathname();
  const [pos, setPos] = useState<{ x: number; y: number } | null>(null);
  const [dragging, setDragging] = useState(false);
  const [hint, setHint] = useState(false);
  const drag = useRef<{ id: number; dx: number; dy: number; moved: number } | null>(null);

  useEffect(() => {
    const place = () => setPos((p) => p ?? { x: window.innerWidth - SIZE - 16, y: window.innerHeight - SIZE - (window.innerWidth < 768 ? 96 : 28) });
    place();
    const onResize = () => setPos((p) => (p ? clamp(p.x, p.y) : p));
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  // The bubble covers what is beside the button: it comes once in a visit, on Home, and is gone after six seconds.
  useEffect(() => {
    if (path !== "/") {
      setHint(false);
      return;
    }
    try {
      if (window.sessionStorage.getItem(GREETED_KEY)) return;
      window.sessionStorage.setItem(GREETED_KEY, "yes");
      setHint(true);
    } catch {
      // Blocked storage: it can't be known whether it was there already, so it stays away.
    }
  }, [path]);
  useEffect(() => {
    if (!hint) return;
    const t = window.setTimeout(() => setHint(false), 6000);
    return () => window.clearTimeout(t);
  }, [hint]);

  if (!pos || NO_ROOM.test(path ?? "")) return null;
  const onRight = pos.x > window.innerWidth / 2;

  return (
    <div className="fixed z-40" style={{ left: pos.x, top: pos.y, width: SIZE, height: SIZE, transition: dragging ? "none" : "left .35s cubic-bezier(.34,1.56,.64,1)" }}>
      {hint && !dragging && (
        <span
          className={`pointer-events-none absolute top-3 whitespace-nowrap rounded-xl bg-white px-3 py-2 text-sm font-bold text-[#2A0D06] shadow-lg ${onRight ? "right-[70px]" : "left-[70px]"}`}
        >
          Hi, I’m Yummy!
        </span>
      )}
      <button
        type="button"
        aria-label="Chat with Yummy, your AI assistant"
        title="Chat with Yummy"
        className="gm-pulse block size-full touch-none rounded-full shadow-[0_6px_16px_rgba(58,13,5,.35)] outline-none transition-transform focus-visible:ring-4 focus-visible:ring-[#6B2410]/40 data-[dragging=true]:scale-110"
        data-dragging={dragging}
        onPointerDown={(e) => {
          e.currentTarget.setPointerCapture(e.pointerId);
          drag.current = { id: e.pointerId, dx: e.clientX - pos.x, dy: e.clientY - pos.y, moved: 0 };
        }}
        onPointerMove={(e) => {
          const d = drag.current;
          if (!d || d.id !== e.pointerId) return;
          const next = clamp(e.clientX - d.dx, e.clientY - d.dy);
          d.moved += Math.abs(next.x - pos.x) + Math.abs(next.y - pos.y);
          if (d.moved > 4) {
            setDragging(true);
            setHint(false);
          }
          setPos(next);
        }}
        onPointerUp={(e) => {
          const d = drag.current;
          drag.current = null;
          if (!d || d.id !== e.pointerId) return;
          if (d.moved <= 4) {
            router.push("/assistant");
            return;
          }
          setDragging(false);
          setPos((p) => (p ? clamp(p.x + SIZE / 2 < window.innerWidth / 2 ? 12 : window.innerWidth - SIZE - 12, p.y) : p));
        }}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            router.push("/assistant");
          }
        }}
      >
        <GudyArt blink className="size-full" />
      </button>
    </div>
  );
}

function clamp(x: number, y: number) {
  const bottom = window.innerWidth < 768 ? 84 : 12;
  return {
    x: Math.min(Math.max(x, 8), window.innerWidth - SIZE - 8),
    y: Math.min(Math.max(y, 72), window.innerHeight - SIZE - bottom),
  };
}
