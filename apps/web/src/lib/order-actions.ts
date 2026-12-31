"use client";

import type { Order } from "@gudmeal/api-client";
import { useMutation, useQueryClient, type UseMutationOptions } from "@tanstack/react-query";
import { useRef } from "react";

/**
 * A mutation behind a button that matters: paying, cancelling, "it never arrived". Two quick presses can both come before
 * the button is drawn as busy, so only the first one is sent. Without a connection it fails at once and says so: by
 * itself it would wait in silence and be sent some time later, when nobody expects it any more.
 */
export function useAction<T, V = void>(options: UseMutationOptions<T, Error, V>) {
  const busy = useRef(false);
  const mutation = useMutation<T, Error, V>({
    ...options,
    networkMode: "always",
    onSettled: (...result) => {
      busy.current = false;
      return options.onSettled?.(...result);
    },
  });
  return {
    ...mutation,
    mutate: (input: V) => {
      if (busy.current) return;
      busy.current = true;
      mutation.mutate(input);
    },
  };
}

/**
 * Something the customer does with an order: the page shows it at once as the server answers it. It is read again also
 * after a refusal, because then it has moved on (and other buttons may be there now).
 */
export function useOrderAction<V = void>(id: string, send: (input: V) => Promise<Order>, done?: () => void) {
  const qc = useQueryClient();
  return useAction<Order, V>({
    mutationFn: send,
    onSuccess: (order) => {
      qc.setQueryData(["order", id], order);
      done?.();
    },
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: ["order", id] });
      void qc.invalidateQueries({ queryKey: ["orders"] });
    },
  });
}
