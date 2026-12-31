import { ApiError, type MoneyReport } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 }); // a busy computer needs longer than the usual second

/** As `GET /v1/admin/reports/money` answers. */
const REPORT: MoneyReport = {
  from: "2026-12-01", to: "2026-12-25", received_kobo: 8_855_000, refunded_kobo: 5_861_000, provider_fees_kobo: 12_050, paid_out_kobo: 900_000,
  income: [
    { key: "commission", label: "Commission from shops", amount_kobo: 157_500 }, { key: "delivery", label: "Delivery, after the riders' pay", amount_kobo: 19_010 },
    { key: "service_fee", label: "Service fees", amount_kobo: 80_000 },
  ],
  costs: [{ key: "provider_fees", label: "The payment provider's fees", amount_kobo: 12_050 }],
  result_kobo: 244_460, vat_kobo: 12_000, owed_change: { customer: 1_772_000, restaurant: -7_500, rider: 60_990, carrier: 0 }, orders_completed: 1_204, refunds: 4,
};
const api = {
  admin: {
    moneyReport: vi.fn(async (_from: string, _to: string) => REPORT),
    bookingsFile: vi.fn(async (_from: string, _to: string) => new Blob(["Date,Time\r\n"], { type: "text/csv" })),
  },
};
vi.mock("@/lib/api", () => ({ useApi: () => api }));

const { default: ReportPage } = await import("./page");
const show = () => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}><ReportPage /></QueryClientProvider>,
);
/** What a card says, amount by amount. */
const amounts = (heading: string) => within(screen.getByRole("heading", { name: heading, level: 2 }).parentElement!).getAllByRole("term")
  .map((name) => [name.textContent, name.nextElementSibling!.textContent]);
const choose = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const files: string[] = [];

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-24T23:30:00Z") }); // half past midnight on the 25th in Lagos
  files.length = 0;
  URL.createObjectURL = vi.fn(() => "blob:bookings");
  URL.revokeObjectURL = vi.fn();
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) { files.push(`${this.href} ${this.download}`); });
});
afterEach(() => { vi.useRealTimers(); cleanup(); vi.clearAllMocks(); vi.restoreAllMocks(); });

describe("the report", () => {
  it("shows this month: what came in and went out, and that it is the result, the VAT and the change in what we owe", async () => {
    show();
    expect(await screen.findByText("1,204")).toBeTruthy();
    expect(api.admin.moneyReport.mock.calls).toEqual([["2026-12-01", "2026-12-25"]]);
    expect(amounts("What came in and what went out")).toEqual([
      ["Received", "₦88,550"], ["Refunded", "-₦58,610"], ["Kept by the payment provider", "-₦120.50"], ["Paid out to shops, riders and transport companies", "-₦9,000"],
    ]);
    expect(amounts("What that is made of")).toEqual([
      ["Our result", "₦2,444.60"], ["VAT for the tax office", "₦120"], ["Paid for orders under way", "₦17,720"], ["Shops", "-₦75"], ["Riders", "₦609.90"],
      ["Transport companies", "₦0"],
    ]);
    expect(amounts("Our result")).toEqual([
      ["Commission from shops", "₦1,575"], ["Delivery, after the riders' pay", "₦190.10"], ["Service fees", "₦800"], ["The payment provider's fees", "-₦120.50"],
      ["Our result", "₦2,444.60"],
    ]);
  });

  it("is of the days that were chosen, and says what is wrong with them", async () => {
    show();
    await screen.findByText("1,204");
    choose("From", "0002-11-01"); // the year is still being typed
    expect(screen.getByText("Choose the first and the last day.")).toBeTruthy();
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "Download every booking" }).disabled).toBe(true);
    api.admin.moneyReport.mockRejectedValueOnce(new ApiError(422, "validation_failed", "Choose at most one year", { field: "to" }));
    choose("From", "2025-11-01");
    expect((await screen.findByText("Choose at most one year")).getAttribute("role")).toBe("alert");
    expect(screen.queryByText("Something went wrong")).toBeNull(); // nothing did, and trying again would not help
    choose("From", "2026-11-01");
    choose("To", "2026-11-30");
    expect(await screen.findByText("1,204")).toBeTruthy();
    expect(screen.queryByText("Choose at most one year")).toBeNull();
    expect(api.admin.moneyReport.mock.calls.slice(1)).toEqual([["2025-11-01", "2026-12-25"], ["2026-11-01", "2026-12-25"], ["2026-11-01", "2026-11-30"]]);
  });

  it("can be asked for again", async () => {
    api.admin.moneyReport.mockRejectedValueOnce(new ApiError(503, "unavailable", "The server is busy"));
    show();
    expect(await screen.findByText("The server is busy")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("1,204")).toBeTruthy();
  });
});

describe("every booking", () => {
  it("is saved as a file of the chosen days, once", async () => {
    show();
    await screen.findByText("1,204");
    choose("To", "2026-12-24");
    const save = screen.getByRole("button", { name: "Download every booking" });
    let answer: (file: Blob) => void = () => undefined;
    api.admin.bookingsFile.mockImplementationOnce(() => new Promise((done) => { answer = done; }));
    fireEvent.click(save);
    fireEvent.click(save);
    await waitFor(() => expect(save.getAttribute("aria-busy")).toBe("true"));
    choose("To", "2026-12-20"); // the file is still that of the days when it was asked for
    await act(async () => answer(new Blob(["x"])));
    expect((await screen.findByText("Saved as yummy-chops-2026-12-01-2026-12-24.csv.")).getAttribute("role")).toBe("status");
    expect(api.admin.bookingsFile.mock.calls).toEqual([["2026-12-01", "2026-12-24"]]);
    expect(files).toEqual(["blob:bookings yummy-chops-2026-12-01-2026-12-24.csv"]);
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:bookings");
  });

  it("says why there is no file, until other days are chosen", async () => {
    show();
    await screen.findByText("1,204");
    const words = "That is more than 50,000 lines. Choose fewer days";
    api.admin.bookingsFile.mockRejectedValueOnce(new ApiError(422, "validation_failed", words));
    fireEvent.click(screen.getByRole("button", { name: "Download every booking" }));
    expect(await screen.findByText(words)).toBeTruthy();
    expect(files).toEqual([]);
    choose("From", "2026-12-10");
    await waitFor(() => expect(screen.queryByText(words)).toBeNull());
  });
});
