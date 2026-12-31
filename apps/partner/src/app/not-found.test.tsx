import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import NotFound from "./not-found";

afterEach(cleanup);

it("shows the way back from an address that has no page", () => {
  render(<NotFound />);
  expect(screen.getByRole("heading").textContent).toBe("There is no page at this address");
  expect(screen.getByRole("link", { name: "Go to the start page" }).getAttribute("href")).toBe("/");
});
