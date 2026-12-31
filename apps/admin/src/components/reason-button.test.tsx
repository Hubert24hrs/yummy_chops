import { ApiError } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ReasonButton } from "./reason-button";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

const send = vi.fn(async (_reason: string): Promise<unknown> => undefined);
const button = () => screen.getByRole<HTMLButtonElement>("button", { name: "Suspend: Suya Lane" });
/** Opens the dialog, and writes a reason. */
function ask(reason?: string) {
  fireEvent.click(button());
  const box = within(screen.getByRole("dialog", { name: "Suspend Suya Lane?" }));
  const field = box.getByLabelText<HTMLTextAreaElement>("Reason (required)");
  if (reason !== undefined) fireEvent.change(field, { target: { value: reason } });
  return { box, field, suspend: box.getByRole<HTMLButtonElement>("button", { name: "Suspend it" }) };
}

/** What the server says about the shop: whether it can be suspended. */
let can = true;
function Shop() {
  const shop = useQuery({ queryKey: ["admin-restaurants"], queryFn: async () => can, initialData: true, staleTime: Infinity });
  return (
    <section tabIndex={-1}>
      <ReasonButton label="Suspend" about="Suya Lane" offered={shop.data} title="Suspend Suya Lane?" action="Suspend it" danger send={send}><p>Nobody can order there.</p></ReasonButton>
    </section>
  );
}

beforeEach(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
  can = true;
  render(<QueryClientProvider client={new QueryClient()}><Shop /></QueryClientProvider>);
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

it("says what happens, needs a reason, sends it once, and the focus stays where the button is", async () => {
  button().focus();
  const { box, field, suspend } = ask("  no ");
  expect(box.getByText("Nobody can order there.")).toBeTruthy();
  expect(field.getAttribute("maxlength")).toBe("300");
  expect(suspend.disabled).toBe(true);
  fireEvent.change(field, { target: { value: " Closed for good " } });
  fireEvent.click(suspend);
  fireEvent.click(suspend);
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(send.mock.calls).toEqual([["Closed for good"]]);
  expect(document.activeElement?.closest("section")).toBeTruthy();
});

it("keeps the reason when the server says no, and forgets it when somebody goes back", async () => {
  send.mockRejectedValueOnce(new ApiError(409, "conflict", "This shop is gone"));
  const { box, field, suspend } = ask("Closed for good");
  fireEvent.click(suspend);
  expect(await box.findByText("This shop is gone")).toBeTruthy();
  expect(field.value).toBe("Closed for good");
  fireEvent.click(box.getByRole("button", { name: "Cancel" }));
  const again = ask();
  expect([again.field.value, again.box.queryByText("This shop is gone")]).toEqual(["", null]);
  expect(send).toHaveBeenCalledTimes(1);
});

it("reads the page again after a no, and still says why when it can't be done any more", async () => {
  send.mockImplementationOnce(async () => {
    can = false; // a colleague was faster
    throw new ApiError(409, "conflict", "This shop is gone");
  });
  button().focus();
  const { box, suspend } = ask("Closed for good");
  fireEvent.click(suspend);
  expect(await box.findByText("This shop is gone")).toBeTruthy();
  await waitFor(() => expect(screen.queryByRole("button", { name: "Suspend: Suya Lane" })).toBeNull());
  fireEvent.click(box.getByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  await waitFor(() => expect(document.activeElement?.tagName).toBe("SECTION")); // the button is gone
});

it("says under the button what the server refused after the dialog was closed", async () => {
  let refuse: (error: Error) => void = () => undefined;
  send.mockImplementationOnce(() => new Promise((_, fail) => { refuse = fail; }));
  const { box, suspend } = ask("Closed for good");
  fireEvent.click(suspend);
  await waitFor(() => expect(send).toHaveBeenCalledTimes(1));
  fireEvent.click(box.getByRole("button", { name: "Close" })); // while it is on its way
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(button().disabled).toBe(true);
  await act(async () => refuse(new ApiError(409, "conflict", "This shop is gone")));
  expect(await screen.findByText("This shop is gone")).toBeTruthy();
  ask();
  expect(screen.queryByText("This shop is gone")).toBeNull();
});
