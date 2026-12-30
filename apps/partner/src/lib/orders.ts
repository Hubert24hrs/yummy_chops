import { ApiError, type Order, type OrderStatus } from "@gudmeal/api-client";
import { useQueries, useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import { useApi } from "./api";
import { useStored } from "./stored";

/** The shop has it: it came in, is being made, or waits to be collected. */
const AT_THE_SHOP: OrderStatus[] = [
  "submitted_to_restaurant", "restaurant_accepted", "preparing", "ready_for_pickup", "rider_assigned",
];
/** On the board until it is delivered (docs/adr/0028-business-branches-and-split-payments.md). */
const ACTIVE: OrderStatus[] = [...AT_THE_SHOP, "picked_up", "in_transit"];
/** Not on the board any more. One that is `cancelled` was never paid, so no shop ever had it: a paid one is refunded (TRANSITIONS
 * in the server's domain/order_state.py). */
const OVER: OrderStatus[] = ["delivered", "completed", "refund_pending", "partially_refunded", "refunded", "disputed"];
/** So many orders at most come from the server at once, the newest. */
export const MOST_ORDERS = 100;

/** What is in an order, as a text that changes when something comes off it or is replaced. What belongs to a line is kept by
 * its place (the ticks while packing, the line somebody picked), so it only counts while this stays the same. */
export const linesKey = (order: Order) => JSON.stringify(order.lines.map((l) => [l.item_id, l.quantity, l.selections]));

/** For what is asked again and again, also in a tab that nobody looks at. The usual second try after a failure would wait
 * there until somebody does, and every later check with it; and a browser that knows that it is offline would let all of
 * them wait without a word. So each check fails or works by itself, and the page says so. */
const KEEPS_ASKING = { refetchIntervalInBackground: true, retry: false, networkMode: "always", refetchOnReconnect: true } as const;

type Api = ReturnType<typeof useApi>;
const ordersOf = (api: Api, rid: string, every?: number) => ({
  queryKey: ["orders", rid], queryFn: () => api.partner.orders(rid, ACTIVE), refetchInterval: every, ...KEEPS_ASKING,
});

/** The shop's orders, for its board. One list with the bell below, which asks for it. */
export function useShopOrders(rid: string) {
  return useQuery(ordersOf(useApi(), rid));
}

/** The orders that are over, the newest first. */
export function useFinishedOrders(rid: string) {
  const api = useApi();
  return useQuery({ queryKey: ["finished-orders", rid], queryFn: () => api.partner.orders(rid, OVER) });
}

/** The orders of several shops, for the bell, which is on every page and asks for them `every` so many milliseconds. Also
 * while the tab is in the background: that is when the sound and the title are needed most. */
export function useOrdersAt(shops: { id: string; every: number }[]) {
  const api = useApi();
  return useQueries({ queries: shops.map(({ id, every }) => ordersOf(api, id, every)) });
}

/** The shop did not call it off itself just now: somebody else did, or the only thing in it was sold out and the customer did
 * not say in time what they want instead. */
const isNews = ({ cancellation, changes }: Order) => !!cancellation
  && (cancellation.by !== "shop" || (changes ?? []).some((c) => c.state === "order_cancelled" && c.answered_by !== "rule"));

/** Orders that were called off while the shop had them, until the shop has seen it. They are not in the list any more, so
 * this device remembers which orders the shop had, and looks up those that disappear. */
export function useCalledOff(rid: string, list: Order[] | undefined) {
  const api = useApi();
  const [had, setHad] = useStored<string[]>(`gudmeal.partner-orders.${rid}.v1`, []);
  useEffect(() => {
    if (!list) return;
    const collected = new Set(list.filter((o) => !AT_THE_SHOP.includes(o.status)).map((o) => o.id));
    setHad((old) => {
      const now = [...new Set([...old, ...list.map((o) => o.id)])].filter((id) => !collected.has(id));
      return now.join() === old.join() ? old : now;
    });
  }, [list, setHad]);

  const gone = list ? had.filter((id) => !list.some((o) => o.id === id)) : [];
  const ended = useQueries({
    queries: gone.map((id) => ({
      queryKey: ["ended-order", id], queryFn: () => api.orders.get(id), staleTime: Infinity,
      refetchInterval: (query: { state: { data?: Order } }) => (query.state.data ? false : 15_000), ...KEEPS_ASKING,
    })),
  });
  const calledOff = ended.flatMap(({ data }) => (data && isNews(data) ? [data] : []));

  // Handed over, called off by the shop itself, or not for this person any more: there is nothing to say.
  const nothing = gone.filter((_, i) => {
    const { data, error } = ended[i]!;
    return data ? !calledOff.includes(data) : error instanceof ApiError && [403, 404].includes(error.status);
  }).join(" ");
  useEffect(() => {
    if (nothing) setHad((old) => old.filter((id) => !nothing.split(" ").includes(id)));
  }, [nothing, setHad]);

  return { calledOff, seen: (order: Order) => setHad((old) => old.filter((id) => id !== order.id)) };
}
