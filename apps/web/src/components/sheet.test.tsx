import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Sheet } from "./sheet";

afterEach(cleanup);

/** A window that can be opened again, with one field or with none. */
function Page({ form = true, onClose }: { form?: boolean; onClose: () => void }) {
  const [open, setOpen] = useState(true);
  const [text, setText] = useState(""); // each letter draws the window anew, as in the real forms
  return (
    <>
      <button onClick={() => setOpen(true)}>Open it</button>
      <Sheet open={open} title="It is not solved" onClose={() => { onClose(); setOpen(false); setText(""); }}>
        {form ? <textarea aria-label="What is still wrong?" value={text} onChange={(e) => setText(e.target.value)} /> : <button>Copy code</button>}
      </Sheet>
    </>
  );
}
/** The dark part beside the window, and the X: both say "Close". */
const [BESIDE, X] = [0, 1];
const close = (which: number) => fireEvent.click(screen.getAllByRole("button", { name: "Close" })[which]!);
const type = () => fireEvent.change(screen.getByLabelText("What is still wrong?"), { target: { value: "The soup was cold" } });

describe("a window from below", () => {
  it("closes by a touch beside it, but not once something was typed in it", () => {
    const onClose = vi.fn();
    render(<Page onClose={onClose} />);
    close(BESIDE);
    expect(onClose).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: "Open it" }));
    type();
    close(BESIDE);
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("dialog")).toBeTruthy();
    close(X);
    expect(onClose).toHaveBeenCalledTimes(2);

    // Opened again it is empty, so a touch beside it closes it once more. Escape closes it either way.
    fireEvent.click(screen.getByRole("button", { name: "Open it" }));
    close(BESIDE);
    expect(onClose).toHaveBeenCalledTimes(3);
    fireEvent.click(screen.getByRole("button", { name: "Open it" }));
    type();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(4);
  });

  it("without a form it closes as before, also after a button in it was pressed", () => {
    const onClose = vi.fn();
    render(<Page form={false} onClose={onClose} />);
    fireEvent.click(screen.getByRole("button", { name: "Copy code" }));
    close(BESIDE);
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
