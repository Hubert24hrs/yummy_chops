import { BarChart, Dialog } from "@gudmeal/ui";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

/** What all three websites share (packages/ui). */

const toView = vi.fn();
beforeAll(() => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute("open"); };
  HTMLElement.prototype.scrollIntoView = toView;
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

function Form({ onClose }: { onClose: () => void }) {
  const [problem, setProblem] = useState(false);
  return (
    <Dialog open title="Add an item" onClose={onClose}>
      <input aria-label="Name" />
      <button onClick={() => setProblem(true)}>Save</button>
      {problem && <div><p role="alert">We couldn&apos;t reach Yummy Chops</p></div>}
    </Dialog>
  );
}

describe("a dialog", () => {
  it("closes by a click beside it, but not once something was typed in it", () => {
    const onClose = vi.fn();
    render(<Form onClose={onClose} />);
    const dialog = screen.getByRole("dialog");
    fireEvent.click(screen.getByLabelText("Name"));
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.click(dialog);
    expect(onClose).toHaveBeenCalledTimes(1);
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Jollof" } });
    fireEvent.click(dialog);
    expect(onClose).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it("brings what went wrong into view", async () => {
    render(<Form onClose={() => undefined} />);
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(toView).toHaveBeenCalledTimes(1));
    expect(toView.mock.contexts[0]).toBe(screen.getByRole("alert"));
  });
});

it("a chart names the highest day, and the one that was tapped", () => {
  const { container } = render(<BarChart label="Sales" data={[{ label: "24 Dec", value: 5 }, { label: "25 Dec", value: 9 }]} format={(n) => `₦${n}`} />);
  const caption = container.querySelector("figcaption")!;
  expect(caption.textContent).toBe("Highest: ₦9 on 25 Dec");
  fireEvent.click(container.querySelector(".group")!);
  expect(caption.textContent).toBe("₦5 on 24 Dec");
});
