import { ApiError } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

const agents = {
  metrics: vi.fn(async (_days: number) => ({
    runs: 12, input_tokens: 4_000, output_tokens: 1_000, cost_usd: 0.05, cost_per_run_usd: 0.004, avg_latency_ms: 900, by_status: { ok: 12 }, by_agent: { orders: 12 },
    model: "test-model", tools: {},
  })),
  invocations: vi.fn(async (): Promise<Record<string, unknown>[]> => [
    { thread_id: "t1", created_at: "2026-12-26T12:00:00Z", tool: "search_shops", status: "ok", error: null, mutating: false, latency_ms: 40, uid: "customer-1" },
  ]),
};
vi.mock("@/lib/api", () => ({ useAgentsApi: () => agents }));

const { default: AiPage } = await import("./page");
function show() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><AiPage /></QueryClientProvider>);
  return qc;
}
const down = () => new ApiError(503, "unavailable", "Yummy is not there right now");

afterEach(() => { cleanup(); vi.clearAllMocks(); });

it("says why the steps can't be read, not that there were none, and can ask for them again", async () => {
  agents.invocations.mockRejectedValueOnce(down());
  show();
  expect(await screen.findByText("Yummy is not there right now")).toBeTruthy();
  expect(screen.queryByText("No invocations yet")).toBeNull();
  expect(await screen.findByText("5,000")).toBeTruthy(); // the figures came
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("search_shops")).toBeTruthy();
  cleanup();
  agents.invocations.mockResolvedValueOnce([]);
  show();
  expect(await screen.findByText("No invocations yet")).toBeTruthy(); // now it is known
});

it("keeps the figures and the steps when a later look fails", async () => {
  const qc = show();
  expect(await screen.findByText("search_shops")).toBeTruthy();
  expect(await screen.findByText("5,000")).toBeTruthy();
  agents.metrics.mockRejectedValueOnce(down());
  agents.invocations.mockRejectedValueOnce(down());
  await act(() => qc.refetchQueries());
  expect((await screen.findAllByRole("status")).map((note) => note.textContent)).toEqual([
    "These figures can't be checked right now. Trying again…", "This list can't be checked right now. Trying again…",
  ]);
  expect([screen.queryByText("search_shops"), screen.queryByText("5,000")]).not.toContain(null);
});
