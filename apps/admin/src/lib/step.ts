import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";

/** A change the server must get once: a second press while it is on its way does nothing, however quick it is. `done` gets
 * the answer when it worked, and the step is busy until that is over too. Without a connection it fails at once, instead of
 * being sent by itself later on, when it may be wrong. */
export function useStep<Input = void, Answer = unknown>(send: (input: Input) => Promise<Answer>, done: (answer: Answer) => unknown) {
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
  });
  const run = (input: Input) => {
    if (sending.current) return;
    sending.current = true;
    step.mutate(input);
  };
  return { run, busy: step.isPending, error: step.error, clear: step.reset };
}

/** After a change to an order or an alert: all that shows them is read again. */
export function useReadAgain() {
  const qc = useQueryClient();
  return () => Promise.all(["admin-order", "alerts", "overview", "riders"].map((key) => qc.invalidateQueries({ queryKey: [key] })));
}
