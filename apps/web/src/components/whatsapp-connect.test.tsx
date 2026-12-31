import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const status = { enabled: true, linked: false, number: null as string | null, linked_at: null, business_number: "+234 800 000 0000", chat_link: null };
const code = { code: "123456", expires_at: "2026-12-26T12:10:00Z", business_number: "+234 800 000 0000", wa_link: "https://wa.me/2348000000000?text=LINK%20123456" };
const api = { whatsapp: { status: vi.fn(async () => status), linkCode: vi.fn(async () => code), disconnect: vi.fn() } };
vi.mock("@/lib/api", () => ({ useApi: () => api }));

const { WhatsAppConnect } = await import("./whatsapp-connect");

const minutes = (n: number) => act(() => vi.advanceTimersByTimeAsync(n * 60_000));
async function askForCode() {
  vi.useFakeTimers({ shouldAdvanceTime: true, now: new Date("2026-12-26T12:00:00Z") });
  render(<QueryClientProvider client={new QueryClient()}><WhatsAppConnect /></QueryClientProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "Connect WhatsApp" }));
  expect((await screen.findByLabelText("Your WhatsApp code")).textContent).toBe("123456");
}

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.clearAllMocks();
  api.whatsapp.status.mockImplementation(async () => status);
});

describe("connecting WhatsApp", () => {
  it("names nothing that can't be ordered yet", async () => {
    render(<QueryClientProvider client={new QueryClient()}><WhatsAppConnect /></QueryClientProvider>);
    expect((await screen.findByText(/^Order food, groceries/)).textContent).not.toMatch(/pharmac|medicine/i);
  });

  it("looks every few seconds whether the code has come, and says so", async () => {
    await askForCode();
    api.whatsapp.status.mockResolvedValue({ ...status, linked: true, number: "+234 801 ••• 1111" });
    await act(() => vi.advanceTimersByTimeAsync(4_000));
    expect(await screen.findByText("+234 801 ••• 1111")).toBeTruthy();
    expect(screen.queryByLabelText("Your WhatsApp code")).toBeNull();
  });

  it("a code that is over is not waited for any longer: a new one can be asked for", async () => {
    await askForCode();
    await minutes(9);
    expect(screen.getByLabelText("Your WhatsApp code")).toBeTruthy();
    await minutes(1.1);
    expect(screen.queryByLabelText("Your WhatsApp code")).toBeNull();
    expect(screen.getByRole("button", { name: "Connect WhatsApp" })).toBeTruthy();
    const asked = api.whatsapp.status.mock.calls.length;
    await minutes(5);
    expect(api.whatsapp.status).toHaveBeenCalledTimes(asked);
  });
});
