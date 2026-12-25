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

/** For what is asked again and again, also in a tab that nobody looks at. The usual second try after a failure would wait
 * there until somebody does, and every later check with it; and a browser that knows that it is offline would let all of
 * them wait without a word. So each check fails or works by itself, and the page says so. */
const KEEPS_ASKING = { refetchIntervalInBackground: true, retry: false, networkMode: "always", refetchOnReconnect: true } as const;

/** The shop's orders: one list for the board and for the bell, which is on every page and asks for it `every` so many
 * milliseconds. Also while the tab is in the background: that is when the sound and the title are needed most. */
export function useShopOrders(rid: string, every?: number) {
  const api = useApi();
  return useQuery({ queryKey: ["orders", rid], queryFn: () => api.partner.orders(rid, ACTIVE), refetchInterval: every, ...KEEPS_ASKING });
}

/** Orders that somebody else called off while the shop had them, until the shop has seen it. They are not in the list any
 * more, so this device remembers which orders the shop had, and looks up those that disappear. */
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
  const calledOff = ended.flatMap(({ data }) => (data?.cancellation && data.cancellation.by !== "shop" ? [data] : []));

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
