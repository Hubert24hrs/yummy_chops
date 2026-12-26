import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useReadAgain, useStep } from "./step";

const read = vi.fn(async (_key: string) => "");
const show = (page: React.ReactNode) => render(<QueryClientProvider client={new QueryClient()}>{page}</QueryClientProvider>);
afterEach(() => { cleanup(); vi.clearAllMocks(); });

// What the pages, and the banner on top of all of them, ask for.
const SHOWN = ["admin-order", "admin-orders", "alerts", "emergencies", "settlements", "payouts", "ledger", "applications"];
function Shown({ name }: { name: string }) {
  useQuery({ queryKey: [name, "one of its lists"], queryFn: () => read(name), staleTime: Infinity });
  return null;
}
function Page() {
  const readAgain = useReadAgain();
  return <>{SHOWN.map((name) => <Shown key={name} name={name} />)}<button onClick={() => void readAgain()}>Changed something</button></>;
}

it("reads all that shows a change again: also the list of orders, the riders' emergencies and the lists of Finance", async () => {
  show(<Page />);
  await waitFor(() => expect(read).toHaveBeenCalledTimes(SHOWN.length));
  read.mockClear();
  fireEvent.click(screen.getByText("Changed something"));
  await waitFor(() => expect(read.mock.calls.map(([name]) => name).sort()).toEqual([...SHOWN].sort()));
});

it("says which of several it is busy with, and stays busy after a no until the page is read again", async () => {
  let refuse: (error: Error) => void = () => undefined;
  let ready: () => void = () => undefined;
  function Two() {
    const step = useStep((_id: string) => new Promise((_, fail) => { refuse = fail; }), () => undefined, () => new Promise<void>((done) => { ready = done; }));
    return <>{["a", "b"].map((id) => <button key={id} onClick={() => step.run(id)}>{`${id}${step.busy && step.input === id ? " works" : ""}${step.error ? ` ${step.error.message}` : ""}`}</button>)}</>;
  }
  const words = () => screen.getAllByRole("button").map((b) => b.textContent);
  show(<Two />);
  fireEvent.click(screen.getByText("b"));
  await waitFor(() => expect(words()).toEqual(["a", "b works"]));
  await act(async () => refuse(new Error("Somebody was faster")));
  expect(words()).toEqual(["a", "b works"]);
  await act(async () => ready());
  await waitFor(() => expect(words()).toEqual(["a Somebody was faster", "b Somebody was faster"]));
});
