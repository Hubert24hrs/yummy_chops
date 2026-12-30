import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

vi.mock("@/lib/api", () => ({ useApi: () => ({ groups: { mine: async () => [], join: vi.fn() } }) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), useSearchParams: () => new URLSearchParams("code=AB3K7P") }));

const { GroupHub } = await import("./group-hub");

afterEach(cleanup);

it("fits every kind of shop that a group can order from, and has the code of an invitation filled in", async () => {
  render(<QueryClientProvider client={new QueryClient()}><GroupHub /></QueryClientProvider>);
  expect(await screen.findByText("No group orders yet")).toBeTruthy();
  expect(screen.getByText(/^Order together from one store\. Everyone picks their own items, and pays/)).toBeTruthy();
  expect((screen.getByLabelText("Group code") as HTMLInputElement).value).toBe("AB3K7P");
});
