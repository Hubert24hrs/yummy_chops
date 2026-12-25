import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/lib/api", () => ({
  publicApi: { catalog: { publicConfig: async () => ({ cash_on_delivery: { max_kobo: 5_000_000, fee_bps: 200, fee_text: "2% of the amount" } }) } },
}));

const { cashCollectionHint, codAboveLimit, useCashCollection } = await import("./cash-on-delivery");

describe("cash on delivery", () => {
  it("the limit and the fee come from the server: the forms promised ₦100,000 and a fixed 1.5%", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
    const { result } = renderHook(() => useCashCollection(), { wrapper });
    expect(result.current).toEqual({ maxKobo: null, feeText: null });
    await waitFor(() => expect(result.current).toEqual({ maxKobo: 5_000_000, feeText: "2% of the amount" }));
    expect(cashCollectionHint(result.current)).toBe("Up to ₦50,000 per package. A collection fee (2% of the amount) is added to your booking.");
  });

  it("names no limit and no rate it does not know yet, and no fee when there is none", () => {
    expect(cashCollectionHint({ maxKobo: null, feeText: null })).toBe("A collection fee is added to your booking.");
    expect(cashCollectionHint({ maxKobo: 5_000_000, feeText: "" })).toBe("Up to ₦50,000 per package.");
    expect(codAboveLimit(9_000_000, null)).toBeNull();
  });

  it("stops an amount above the limit before it reaches the server", () => {
    expect(codAboveLimit(5_000_000, 5_000_000)).toBeNull();
    expect(codAboveLimit(5_000_100, 5_000_000)).toBe("A rider can collect at most ₦50,000 per package");
  });
});
