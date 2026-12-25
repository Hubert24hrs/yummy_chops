import { onlineManager, useMutation } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, expect, it, vi } from "vitest";

const inside = ({ children }: { children: ReactNode }) => children;
vi.mock("@/lib/auth", () => ({ AuthProvider: inside }));
vi.mock("@/lib/cart", () => ({ CartProvider: inside }));
vi.mock("@/lib/location", () => ({ LocationProvider: inside }));
vi.mock("./where-to-deliver-prompt", () => ({ WhereToDeliverPrompt: () => null }));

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
