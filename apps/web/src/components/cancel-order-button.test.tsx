import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CancelOrderButton } from "./cancel-order-button";

afterEach(cleanup);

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
    expect(onConfirm.mock.calls).toEqual([[undefined]]); // why is asked, and need not be said
  });

  it("says what happens to the money of a paid order", () => {
    render(<CancelOrderButton shortCode="BZ8TH3" onConfirm={vi.fn()} pending={false} money="₦19,202.56 is paid back to you" />);
    fireEvent.click(screen.getByRole("button", { name: "Cancel order" }));
    expect(screen.getByText("Order #BZ8TH3 will be cancelled, and ₦19,202.56 is paid back to you. This cannot be undone.")).toBeTruthy();
  });

  it("passes on why, from the list or in the customer's own words", () => {
    const onConfirm = vi.fn();
    render(<CancelOrderButton shortCode="BZ8TH3" onConfirm={onConfirm} pending={false} />);
    const cancel = (answer: () => void) => {
      fireEvent.click(screen.getByRole("button", { name: "Cancel order" }));
      expect(screen.getAllByRole<HTMLInputElement>("radio").some((r) => r.checked)).toBe(false); // nothing is said for them
      answer();
      fireEvent.click(screen.getByRole("button", { name: "Yes, cancel it" }));
    };
    cancel(() => fireEvent.click(screen.getByRole("radio", { name: "It takes too long" })));
    cancel(() => {
      fireEvent.click(screen.getByRole("radio", { name: "Something else" }));
      fireEvent.change(screen.getByLabelText("Why are you cancelling?"), { target: { value: " My guests can't come " } });
    });
    cancel(() => {
      fireEvent.click(screen.getByRole("radio", { name: "Something else" }));
      expect(screen.getByLabelText<HTMLTextAreaElement>("Why are you cancelling?").value).toBe("");
    });
    expect(onConfirm.mock.calls).toEqual([["It takes too long"], ["My guests can't come"], [undefined]]);
  });

  it("speaks of a booking for packages, and takes other words for its button", () => {
    render(<CancelOrderButton shortCode="BZ8TH3" onConfirm={vi.fn()} pending={false} thing="booking" label="Cancel and refund" />);
    fireEvent.click(screen.getByRole("button", { name: "Cancel and refund" }));
    expect(screen.getByRole("dialog", { name: "Cancel this booking?" })).toBeTruthy();
    expect(screen.getByRole("radio", { name: "I don't need to send it any more" })).toBeTruthy();
    expect(screen.queryByRole("radio", { name: /order/i })).toBeNull();
    expect(screen.getByText("Booking #BZ8TH3 will be cancelled. This cannot be undone.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Keep my booking" })).toBeTruthy();
  });
});
