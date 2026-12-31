import { onlineManager, useMutation, useQuery } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, expect, it, vi } from "vitest";

const inside = ({ children }: { children: ReactNode }) => children;
vi.mock("@/lib/auth", () => ({ AuthProvider: inside }));

const { Providers } = await import("./providers");

afterEach(() => { cleanup(); onlineManager.setOnline(true); });

it("lets a form without a connection fail at once, instead of sending it by itself some time later", async () => {
  const send = vi.fn(async () => { throw new Error("We couldn't reach Yummy Chops."); });
  function Form() {
    const step = useMutation({ mutationFn: send });
    return <><button onClick={() => step.mutate()} disabled={step.isPending}>Send</button><p>{step.error?.message}</p></>;
  }
  render(<Providers><Form /></Providers>);
  onlineManager.setOnline(false); // the browser knows it
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  expect(await screen.findByText("We couldn't reach Yummy Chops.")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Send" })).toHaveProperty("disabled", false);
  expect(send).toHaveBeenCalledTimes(1);
});

it("lets a page that opens without a connection say so, instead of showing that there is nothing, and reads it when the line is back", async () => {
  const read = vi.fn(async (): Promise<string[]> => { throw new Error("We couldn't reach Yummy Chops."); });
  function Page() {
    const list = useQuery({ queryKey: ["list"], queryFn: read, retry: false });
    return <p>{list.isLoading ? "Loading" : list.error ? list.error.message : list.data?.join(", ") ?? "Nobody is waiting"}</p>;
  }
  const { rerender } = render(<Providers><p>Another page</p></Providers>);
  act(() => onlineManager.setOnline(false)); // the line goes while the Command Centre is open, and somebody goes on to the next page
  rerender(<Providers><Page /></Providers>);
  expect(await screen.findByText("We couldn't reach Yummy Chops.")).toBeTruthy();
  read.mockResolvedValue(["Chidi", "Bisi"]);
  act(() => onlineManager.setOnline(true));
  expect(await screen.findByText("Chidi, Bisi")).toBeTruthy();
});
