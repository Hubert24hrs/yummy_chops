import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

const push = vi.fn();
const join = vi.fn(async (_code: string, _name?: string) => ({ id: "g1" }));
let user: { uid: string; displayName: string | null } = { uid: "u1", displayName: null };
vi.mock("@/lib/api", () => ({ useApi: () => ({ groups: { mine: async () => [], join } }) }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user }) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }), useSearchParams: () => new URLSearchParams("code=AB3K7P") }));

const { GroupHub } = await import("./group-hub");
const show = () => render(<QueryClientProvider client={new QueryClient()}><GroupHub /></QueryClientProvider>);

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

it("fits every kind of shop that a group can order from, and has the code of an invitation filled in", async () => {
  show();
  expect(await screen.findByText("No group orders yet")).toBeTruthy();
  expect(screen.getByText(/^Order together from one store\. Everyone picks their own items, and pays/)).toBeTruthy();
  expect((screen.getByLabelText("Group code") as HTMLInputElement).value).toBe("AB3K7P");
});

it("somebody without a name is asked for one, so that the others know whose dishes are whose", async () => {
  user = { uid: "u1", displayName: null };
  show();
  expect(screen.getByText("So the others know which dishes are yours.")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Join" }));
  expect(screen.getByRole("alert").textContent).toBe("Enter your name");
  expect(document.activeElement).toBe(screen.getByLabelText("Your name"));
  expect(join).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("Your name"), { target: { value: " Ngozi " } });
  expect(screen.queryByRole("alert")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Join" }));
  await waitFor(() => expect(push).toHaveBeenCalledWith("/group/g1"));
  expect(join).toHaveBeenCalledWith("AB3K7P", "Ngozi");
});

it("a name from Profile counts", async () => {
  user = { uid: "u1", displayName: "Ada Obi" };
  show();
  expect(screen.queryByLabelText("Your name")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Join" }));
  await waitFor(() => expect(join).toHaveBeenCalledWith("AB3K7P", undefined));
});
