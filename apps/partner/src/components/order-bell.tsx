"use client";

import { formatWhen } from "@gudmeal/api-client";
import { Button } from "@gudmeal/ui";
import { BellRing, CircleX, VolumeX, WifiOff } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef } from "react";
import { useCalledOff, useShopOrders } from "@/lib/orders";
import { allowSound, ring, type Sound } from "@/lib/sound";

const CHECK_EVERY = 5_000;
const RING_EVERY = 20_000;
/** Without a connection it goes on for as long as the shop can still answer, and for a minute at least. */
const RINGS_ON_SECONDS = 60;

/** Rings when something new is in the list, also for what came while the page was silent. `ids`: joined, so that the same
 * list from the next check is not news. */
function useRing(what: Parameters<typeof ring>[0], ids: string, playing: boolean) {
  const heard = useRef<string[]>([]);
  useEffect(() => {
    if (!playing) return;
    const now = ids.split(" ").filter(Boolean);
    if (now.some((id) => !heard.current.includes(id))) ring(what);
    heard.current = now;
  }, [what, ids, playing]);
}

/** On every page of the shop's site: new orders ring until somebody answers them, and an order that was called off is
 * announced, so that nobody goes on working on it. */
export function OrderBell({ rid, sound }: { rid: string; sound: Sound }) {
  const path = usePathname();
  const onBoard = path.startsWith(`/r/${rid}/orders`);
  const orders = useShopOrders(rid, CHECK_EVERY);
  const { calledOff, seen } = useCalledOff(rid, orders.data);
  const waiting = (orders.data ?? []).filter((o) => o.status === "submitted_to_restaurant");
  const unanswered = waiting.length;
  // Every check moves this on. When none gets through, nobody knows whether the orders still wait: it must end.
  const until = Math.max(...waiting.map((o) => orders.dataUpdatedAt + Math.max(o.accept_seconds_left ?? Infinity, RINGS_ON_SECONDS) * 1000));

  useRing("order", waiting.map((o) => o.id).join(" "), sound.playing);
  useRing("cancelled", calledOff.map((o) => o.id).join(" "), sound.playing);
  const end = useRef(until);
  useEffect(() => { end.current = until; }, [until]);
  const again = sound.playing && unanswered > 0;
  useEffect(() => {
    if (!again) return;
    const timer = setInterval(() => { if (Date.now() < end.current) ring("order"); }, RING_EVERY);
    return () => clearInterval(timer);
  }, [again]);

  useEffect(() => {
    const page = onBoard ? "Orders · " : "";
    document.title = `${unanswered ? `(${unanswered}) New orders · ` : page}Yummy Chops Partner`;
    return () => { document.title = "Yummy Chops Partner"; }; // signed out, or choosing another shop: no bell looks after it
  }, [unanswered, onBoard, path]);

  return (
    <>
      {/* What needs somebody now stays in sight on a long page. Many cancelled orders scroll in half of it: they hide
          neither the page nor the new orders. */}
      <div className="sticky top-0 z-20">
        <div role="status">
          {unanswered > 0 && !onBoard && (
            <Link href={`/r/${rid}/orders`} className="flex min-h-11 items-center gap-2 border-b border-border bg-primary px-4 py-2 font-semibold text-on-primary sm:px-6">
              <BellRing className="size-5 shrink-0" aria-hidden="true" />
              <span>
                {unanswered === 1 ? "A new order is waiting for your answer." : `${unanswered} new orders are waiting for your answer.`}{" "}
                <span className="underline">{unanswered === 1 ? "See it" : "See them"}</span>
              </span>
            </Link>
          )}
        </div>
        <div className="max-h-[50dvh] overflow-y-auto">
          {calledOff.map((order) => (
            <div key={order.id} role="alert" className="flex flex-wrap items-center gap-3 border-b border-border bg-danger px-4 py-3 text-on-primary sm:px-6">
              <CircleX className="size-6 shrink-0" aria-hidden="true" />
              <p className="min-w-40 flex-1">
                <strong className="block">Order {order.short_code} was cancelled</strong>
                {order.cancellation?.text}{order.accepted_at ? " Please stop working on it." : ""}
                <span className="block text-sm">{formatWhen(order.cancelled_at)}</span>
              </p>
              <Button variant="outline" className="min-h-11" onClick={() => seen(order)}
                aria-label={`OK, I have seen that order ${order.short_code} was cancelled`}>OK</Button>
            </div>
          ))}
        </div>
      </div>
      <div role="status">
        {orders.isError && (
          <p className="flex items-center gap-2 border-b border-border bg-accent-soft px-4 py-3 text-sm sm:px-6">
            <WifiOff className="size-5 shrink-0" aria-hidden="true" /> New orders can&apos;t be checked right now. Trying again…
          </p>
        )}
        {sound.blocked && (
          <div className="flex flex-wrap items-center gap-3 border-b border-border bg-accent-soft px-4 py-2 text-sm sm:px-6">
            <VolumeX className="size-5 shrink-0" aria-hidden="true" />
            <p className="min-w-40 flex-1">Your browser keeps this page silent until you touch it, so new orders can&apos;t ring.</p>
            <Button variant="secondary" className="min-h-11" onClick={allowSound}>Let it ring</Button>
          </div>
        )}
      </div>
    </>
  );
}
