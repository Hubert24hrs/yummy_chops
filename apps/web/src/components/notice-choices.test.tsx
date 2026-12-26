import { ApiError, type CustomerProfile } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

configure({ asyncUtilTimeout: 4_000 });

let profile: Partial<CustomerProfile>;
let ways: Record<string, boolean> | undefined;
let linked = false;
const api = {
  me: {
    profile: vi.fn(async () => profile),
    updateProfile: vi.fn(async ({ notices }: { notices: object }) => (profile = { ...profile, notices: { ...profile.notices!, ...notices } })),
  },
  whatsapp: { status: vi.fn(async () => ({ enabled: true, linked })) },
};
vi.mock("@/lib/api", () => ({ useApi: () => api, publicApi: { catalog: { publicConfig: async () => ({ notices: ways }) } } }));

const { NoticeChoices } = await import("./notice-choices");

function Page() {
  const { data } = useQuery({ queryKey: ["profile"], queryFn: api.me.profile });
  return data?.notices ? <NoticeChoices chosen={data.notices} /> : null;
}
const show = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><Page /></QueryClientProvider>);
const choice = (name: string) => screen.getByRole("switch", { name }) as HTMLInputElement;

beforeEach(() => {
  profile = { notices: { rewards: true, email: true, sms: false, whatsapp: false } };
  ways = { email: true, sms: true, whatsapp: true };
  linked = false;
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("choosing which notices somebody wants", () => {
  it("offers only what the server can send, and says what always comes", async () => {
    ways = { email: false, sms: false, whatsapp: false };
    show();
    await screen.findByRole("switch", { name: "Points and Plus on this phone" });
    expect(screen.getByText("News about an order, your money or an answer from us always reaches you in the app.")).toBeTruthy();
    expect(screen.getAllByRole("switch")).toHaveLength(1);
    expect(api.whatsapp.status).not.toHaveBeenCalled();
    cleanup();

    ways = undefined; // a server that does not say it
    show();
    expect(await screen.findAllByRole("switch")).toHaveLength(1);
    cleanup();

    ways = { email: true, sms: true, whatsapp: true };
    show();
    await screen.findByRole("switch", { name: "E-mail" });
    expect(screen.getAllByRole("switch").map((s) => (s as HTMLInputElement).checked)).toEqual([true, true, false, false]);
    expect(choice("Text messages (only for people without the app)")).toBeTruthy();
  });

  it("says next to WhatsApp that no number is connected, and only then", async () => {
    show();
    expect(await screen.findByText(/^No WhatsApp number is connected yet/)).toBeTruthy();
    cleanup();
    linked = true;
    show();
    await screen.findByRole("switch", { name: "WhatsApp" });
    await waitFor(() => expect(api.whatsapp.status).toHaveBeenCalledTimes(2));
    expect(screen.queryByText(/No WhatsApp number/)).toBeNull();
  });

  it("sends only what changed, once for two presses, and shows it at once", async () => {
    show();
    await screen.findByRole("switch", { name: "E-mail" });
    let answer = () => undefined as void;
    api.me.updateProfile.mockImplementationOnce(() => new Promise((done) => {
      answer = () => done({ notices: { rewards: true, email: false, sms: true, whatsapp: false } });
    }));
    fireEvent.click(choice("E-mail"));
    fireEvent.click(choice("E-mail"));
    await waitFor(() => expect(choice("E-mail").checked).toBe(false));
    expect(api.me.updateProfile).toHaveBeenCalledTimes(1);
    expect(api.me.updateProfile).toHaveBeenCalledWith({ notices: { email: false } });

    // Another one meanwhile: the late answer about the e-mail does not turn it back.
    fireEvent.click(choice("Points and Plus on this phone"));
    await waitFor(() => expect(choice("Points and Plus on this phone").checked).toBe(false));
    expect(api.me.updateProfile).toHaveBeenLastCalledWith({ notices: { rewards: false } });
    answer();
    await new Promise((later) => setTimeout(later, 20));
    expect(choice("E-mail").checked).toBe(false);
    expect(choice("Points and Plus on this phone").checked).toBe(false);
  });

  it("goes back to what was saved when the server says no, in its words", async () => {
    api.me.updateProfile.mockRejectedValueOnce(new ApiError(429, "rate_limited", "Too many tries. Please wait a moment."));
    show();
    await screen.findByRole("switch", { name: "E-mail" });
    fireEvent.click(choice("E-mail"));
    expect((await screen.findByRole("alert")).textContent).toBe("Too many tries. Please wait a moment.");
    expect(choice("E-mail").checked).toBe(true);
  });
});
