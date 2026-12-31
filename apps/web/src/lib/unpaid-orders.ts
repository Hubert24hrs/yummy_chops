"use client";

import { ApiError, type Order, type Quote } from "@gudmeal/api-client";
import { useQueryClient, type QueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useApi } from "./api";

const STORAGE_KEY = "gudmeal.checkout.unpaid.v1";
/** How long a new price waits until the old order is called off. On a bad line it goes on without. */
const WAIT_MS = 10_000;
/** Paid, and still to come. */
const COMING = new Set<Order["status"]>([
  "paid", "submitted_to_restaurant", "restaurant_accepted", "preparing", "ready_for_pickup", "rider_assigned", "picked_up", "in_transit",
]);

/** Something that was ordered at checkout and is not paid. */
export interface UnpaidOrder {
  /** The price it was ordered for. One price makes one order, however often it is sent. */
  quote: string;
  /** Null while nobody knows whether it was made: the answer did not arrive. */
  order: string | null;
  restaurant_id: string;
  /** What is in it, as text. */
  lines: string;
}

/** "paid": they have paid for it after all, and it is coming. "gone": there is nothing to call off (any more). */
type Became = "cancelled" | "paid" | "gone" | "unknown";
/** `why`: nobody wants it any more, with the reason for our team. `ending`: it is being called off. */
type Kept = UnpaidOrder & { why?: string; ending?: Promise<Became> };

/** Why an order is called off that they walked away from. */
export const NOT_PAID = "Not paid at checkout";

/** The price is not valid any more. No order was made from it. */
export function needsNewPrice(error: unknown): boolean {
  return error instanceof ApiError && (error.code === "quote_expired" || error.code === "price_changed");
}

/** What this tab ordered before the page was loaded again. */
function readSaved(): Kept[] {
  try {
    const saved = JSON.parse(window.sessionStorage.getItem(STORAGE_KEY) ?? "[]") as UnpaidOrder[];
    return saved.map((o) => ({ ...o, why: NOT_PAID }));
  } catch {
    return []; // storage unavailable or unreadable
  }
}

function unpaidOrders(api: ReturnType<typeof useApi>, qc: QueryClient) {
  const orders = new Map(readSaved().map((o) => [o.quote, o]));
  let paying: Promise<unknown> = Promise.resolve();

  function save() {
    try {
      const plain = [...orders.values()].map(({ quote, order, restaurant_id, lines }) => ({ quote, order, restaurant_id, lines }));
      window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(plain));
    } catch {
      /* storage unavailable: this page still knows them */
    }
  }
  function forget(quote: string) {
    orders.delete(quote);
    save();
  }

  /**
   * The server would also call off an order that is paid (the money goes back), and the payment company may know of a payment
   * that has not reached us yet. So both are asked first.
   */
  async function end(kept: Kept): Promise<Became> {
    kept.order ??= (await api.orders.getQuote(kept.quote)).order_id ?? null;
    if (!kept.order) return "gone"; // it was never made
    const order = await api.orders.get(kept.order);
    if (order.status !== "draft" && order.status !== "pending_payment") return COMING.has(order.status) ? "paid" : "gone";
    const { reference } = order.payment;
    if (reference && (await api.payments.verify(reference)).status === "succeeded") return "paid";
    await api.orders.cancel(kept.order, kept.why);
    return "cancelled";
  }

  async function tryToEnd(kept: Kept): Promise<Became> {
    try {
      const became = await end(kept);
      forget(kept.quote);
      return became;
    } catch (e) {
      kept.ending = undefined; // it is tried again the next time
      if (!(e instanceof ApiError && e.status === 404)) return "unknown";
      forget(kept.quote); // it is not theirs: they have signed out since
      return "gone";
    }
  }

  /**
   * Calls off those that nobody wants any more (`which`), and those that could not be called off before. It never fails: a
   * customer who can't call something off can still order. `paid`: these have been paid after all, and are left alone. `sure`:
   * we know what became of each of them.
   */
  async function callOff(which: (o: UnpaidOrder) => boolean, why: string) {
    for (const o of orders.values()) if (which(o)) o.why ??= why;
    const off = [...orders.values()].filter((o) => o.why);
    // Asked again, a price gives its order again, also when that is cancelled: it must not come back from memory.
    qc.removeQueries({ queryKey: ["quote"], predicate: ({ state }) => off.some((o) => o.quote === (state.data as Quote | undefined)?.id) });
    let timer: ReturnType<typeof setTimeout> | undefined;
    const tooLong = new Promise<Became>((done) => { timer = setTimeout(done, WAIT_MS, "unknown"); });
    const became = await Promise.all(off.map((o) => Promise.race([(o.ending ??= tryToEnd(o)), tooLong])));
    clearTimeout(timer);
    if (became.includes("cancelled")) void qc.invalidateQueries({ queryKey: ["orders"] });
    return { cancelled: became.includes("cancelled"), paid: off.filter((_, i) => became[i] === "paid"), sure: !became.includes("unknown") };
  }

  return {
    callOff,
    /** They are on Orders from now on: their payment page opens. */
    forget: (quotes: string[]) => quotes.forEach(forget),
    /** It was ordered for this price, or may have been, and is still wanted. */
    has(quote: string) {
      const kept = orders.get(quote);
      return Boolean(kept && !kept.why);
    },
    /** Makes the order of a price. It is remembered from before it is sent, as the answer may get lost. */
    async make(what: Omit<UnpaidOrder, "order">, send: () => Promise<Pick<Order, "id">>): Promise<string> {
      const kept: Kept = { ...what, order: orders.get(what.quote)?.order ?? null };
      orders.set(what.quote, kept);
      save();
      try {
        kept.order = (await send()).id;
        save();
        return kept.order;
      } catch (e) {
        if (needsNewPrice(e)) forget(what.quote);
        throw e;
      }
    },
    /** `work` makes the orders and starts their payment. Whoever wants to call them off waits for `settled`. */
    pay<T>(work: () => Promise<T>): Promise<T> {
      const running = work();
      paying = running.catch(() => undefined);
      return running;
    },
    settled: () => paying,
  };
}

/**
 * The orders that checkout makes, until their payment page opens. Pressing Pay again goes on with them. As soon as something
 * else is wanted, or the page is left, they are called off: otherwise they would wait on Orders for half an hour beside the
 * new ones, where they can be paid by mistake, and hold on to the voucher. The tab remembers them when it is loaded again.
 */
export function useUnpaidOrders() {
  const api = useApi();
  const qc = useQueryClient();
  const [unpaid] = useState(() => unpaidOrders(api, qc));
  useEffect(() => () => void unpaid.settled().then(() => unpaid.callOff(() => true, NOT_PAID)), [unpaid]);
  return unpaid;
}
