import { useMutation, type UseMutationOptions } from "@tanstack/react-query";
import { useRef } from "react";

/** Something that a press starts, one at a time: `isPending` reaches the page a moment after the press, so a button that is
 * switched off then does not keep out a quick second one. */
export function useAction<Result, What = void>(options: UseMutationOptions<Result, Error, What>) {
  const running = useRef(false);
  const { mutate, ...action } = useMutation({
    ...options,
    onSettled: (...args) => {
      running.current = false;
      return options.onSettled?.(...args);
    },
  });
  const run = (what: What) => {
    if (running.current) return;
    running.current = true;
    mutate(what);
  };
  return { ...action, run };
}
