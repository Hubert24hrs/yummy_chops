import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { CancelOrderButton } from "./cancel-order-button";

// jsdom has no <dialog> methods; the shared Dialog calls them.
HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };

describe("CancelOrderButton", () => {
  it("asks first, like the app: one click no longer cancels a paid order", () => {
    const onConfirm = vi.fn();
    render(<CancelOrderButton shortCode="BZ8TH3" onConfirm={onConfirm} pending={false} />);
    fireEvent.click(screen.getByRole("button", { name: "Cancel order" }));
    expect(onConfirm).not.toHaveBeenCalled();
    expect(screen.getByText("Order #BZ8TH3 will be cancelled. This cannot be undone.")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Keep my order" }));
    expect(onConfirm).not.toHaveBeenCalled();
    expect(screen.queryByText(/will be cancelled/)).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Cancel order" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, cancel it" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });
});
