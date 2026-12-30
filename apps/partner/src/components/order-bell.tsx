"use client";

import { formatWhen } from "@gudmeal/api-client";
import { Button } from "@gudmeal/ui";
import { BellRing, CircleX, VolumeX, WifiOff } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef } from "react";
import { branchLine } from "@/lib/branch";
import { useCalledOff, useOrdersAt, useShopOrders } from "@/lib/orders";
import { useMyShops } from "@/lib/shops";
import { allowSound, ring, type Sound } from "@/lib/sound";

const CHECK_EVERY = 5_000;
/** The other branches of this person: they have somebody of their own, who hears it first. */
const CHECK_OTHERS_EVERY = 15_000;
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

/** New orders ring until somebody answers them, at all the shops and branches of this person, and an order that was called
 * off is announced, so that nobody goes on working on it. On every page of a shop (`rid`), and where somebody chooses one. */
export function OrderBell({ rid, sound }: { rid?: string; sound: Sound }) {
  const path = usePathname();
  const board = `/r/${rid}/orders`;
  const onBoard = path === board;
  const mine = useMyShops(true);
  const others = (mine.data ?? []).filter((m) => m.restaurant.id !== rid).map((m) => m.restaurant);
  const lists = useOrdersAt([
    ...(rid ? [{ id: rid, every: CHECK_EVERY }] : []), ...others.map((r) => ({ id: r.id, every: CHECK_OTHERS_EVERY })),
  ]);
  const waiting = lists.flatMap((list, i) => {
    const other = others[rid ? i - 1 : i];
    const orders = (list.data ?? []).filter((o) => o.status === "submitted_to_restaurant");
    return orders.length ? [{
      id: other?.id ?? rid!, where: other && `${other.name}, ${branchLine(other)}`, orders,
      // Every check moves this on. When none gets through, nobody knows whether the orders still wait: it must end.
      until: Math.max(...orders.map((o) => list.dataUpdatedAt + Math.max(o.accept_seconds_left ?? Infinity, RINGS_ON_SECONDS) * 1000)),
    }] : [];
  });
  const unanswered = waiting.flatMap((shop) => shop.orders).length;
  const until = Math.max(...waiting.map((shop) => shop.until));

  useRing("order", waiting.flatMap((shop) => shop.orders.map((o) => o.id)).join(" "), sound.playing);
  const end = useRef(until);
  useEffect(() => { end.current = until; }, [until]);
  const again = sound.playing && unanswered > 0;
  useEffect(() => {
    if (!again) return;
    const timer = setInterval(() => { if (Date.now() < end.current) ring("order"); }, RING_EVERY);
    return () => clearInterval(timer);
  }, [again]);

  const title = `${unanswered ? `(${unanswered}) New orders · ` : path.startsWith(board) ? "Orders · " : ""}Yummy Chops Partner`;
  useEffect(() => {
    const write = () => { if (document.title !== title) document.title = title; };
    write();
    // Next.js writes its own title when a page is opened, and also when only what follows the ? changes: some time after this.
    const rewritten = new MutationObserver(write);
    rewritten.observe(document.head, { childList: true, subtree: true, characterData: true });
    return () => {
      rewritten.disconnect();
      document.title = "Yummy Chops Partner"; // signed out, or on the way to another shop: no bell looks after it
    };
  }, [title]);

  return (
    <>
      {/* What needs somebody now stays in sight on a long page. Many cancelled orders scroll in half of it: they hide
          neither the page nor the new orders. */}
      <div className="sticky top-0 z-20">
        <div role="status">
          {waiting.filter((shop) => shop.where || !onBoard).map(({ id, where, orders }) => (
            <Link key={id} href={`/r/${id}/orders`} className="flex min-h-11 items-center gap-2 border-b border-border bg-primary px-4 py-2 font-semibold text-on-primary sm:px-6">
              <BellRing className="size-5 shrink-0" aria-hidden="true" />
              <span>
                {orders.length === 1 ? "A new order is waiting" : `${orders.length} new orders are waiting`} {where ? `at ${where}` : "for your answer"}.{" "}
                <span className="underline">{orders.length === 1 ? "See it" : "See them"}</span>
              </span>
            </Link>
          ))}
        </div>
        {rid && <CalledOff rid={rid} sound={sound} />}
      </div>
      <div role="status">
        {(lists.some((list) => list.isError) || (mine.isError && !mine.data)) && (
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

/** The orders of this shop that somebody else called off, until the shop has seen it. */
function CalledOff({ rid, sound }: { rid: string; sound: Sound }) {
  const { calledOff, seen } = useCalledOff(rid, useShopOrders(rid).data);
  useRing("cancelled", calledOff.map((o) => o.id).join(" "), sound.playing);
  return (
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
  );
}
