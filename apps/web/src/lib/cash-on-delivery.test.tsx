import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/lib/api", () => ({
  publicApi: { catalog: { publicConfig: async () => ({ cash_on_delivery: { max_kobo: 5_000_000, fee_bps: 150 } }) } },
}));

const { codAboveLimit, codLimitText, useCodLimit } = await import("./cash-on-delivery");

describe("cash on delivery limit", () => {
  it("comes from the server, which allows ₦50,000 (what a rider may carry), not the ₦100,000 the forms promised", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
    const { result } = renderHook(() => useCodLimit(), { wrapper });
    expect(result.current).toBeNull();
    await waitFor(() => expect(result.current).toBe(5_000_000));
    expect(codLimitText(result.current)).toBe("Up to ₦50,000 per package. ");
  });

  it("says nothing about a limit it does not know yet", () => {
    expect(codLimitText(null)).toBe("");
    expect(codAboveLimit(9_000_000, null)).toBeNull();
  });

  it("stops an amount above the limit before it reaches the server", () => {
    expect(codAboveLimit(5_000_000, 5_000_000)).toBeNull();
    expect(codAboveLimit(5_000_100, 5_000_000)).toBe("A rider can collect at most ₦50,000 per package");
  });
});
