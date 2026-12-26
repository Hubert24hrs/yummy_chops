import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";

/** A change the server must get once: a second press while it is on its way does nothing, however quick it is. `done` gets
 * the answer when it worked, and the step is busy until that is over too. Without a connection it fails at once, instead of
 * being sent by itself later on, when it may be wrong. `failed`: what to do besides showing the `error`. */
export function useStep<Input = void, Answer = unknown>(
  send: (input: Input) => Promise<Answer>, done: (answer: Answer) => unknown, failed?: () => void,
) {
  const sending = useRef(false);
  const step = useMutation({
    networkMode: "always",
    mutationFn: async (input: Input) => {
      try {
        return await send(input);
      } finally {
        sending.current = false;
      }
    },
    onSuccess: done,
    onError: () => failed?.(),
  });
  const run = (input: Input) => {
    if (sending.current) return;
    sending.current = true;
    step.mutate(input);
  };
  return { run, busy: step.isPending, error: step.error, clear: step.reset };
}

const KEYS = ["admin-order", "alerts", "overview", "riders", "refunds", "payments", "checks", "tickets", "admin-restaurants", "shop-record", "rider-kyc"];

/** After a change to an order, to money, to a request or to an alert: all that shows them is read again. */
export function useReadAgain() {
  const qc = useQueryClient();
  return () => Promise.all(KEYS.map((key) => qc.invalidateQueries({ queryKey: [key] })));
}
