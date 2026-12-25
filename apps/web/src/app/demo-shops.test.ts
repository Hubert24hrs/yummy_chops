import { beforeEach, describe, expect, it, vi } from "vitest";

/** What `/v1/config/public` answers; null: the server does not answer. */
let config: Record<string, unknown> | null = {};
const shop = { restaurant: { id: "r-jj", name: "Jollof Junction", area: "Lekki", description: "", cuisines: [] } };

vi.mock("server-only", () => ({}));
vi.mock("next/navigation", () => ({ notFound: vi.fn() }));
vi.mock("@gudmeal/api-client", async (original) => ({
  ...(await original<typeof import("@gudmeal/api-client")>()),
  createApi: () => ({
    catalog: {
      publicConfig: async () => {
        if (!config) throw new Error("Unavailable");
        return config;
      },
      restaurants: async () => [{ id: "r-jj" }],
      restaurant: async () => shop,
    },
  }),
}));

const { default: sitemap } = await import("./sitemap");
const { generateMetadata } = await import("./restaurants/[id]/page");
const { generateMetadata: pharmacyMetadata } = await import("./pharmacy/page");
const props = { params: Promise.resolve({ id: "r-jj" }), searchParams: Promise.resolve({}) };
const listed = async () => (await sitemap()).some((page) => page.url.endsWith("/restaurants/r-jj"));

beforeEach(() => {
  config = {};
});

/** The test server is filled with invented shops: search engines must not list them as real ones. */
describe("shops in search engines", () => {
  it("invented shops stay out: not in the sitemap, and their pages ask not to be listed", async () => {
    config = { demo_shops: true };
    expect(await listed()).toBe(false);
    expect((await sitemap()).some((page) => page.url.endsWith("/food"))).toBe(true); // our own pages stay
    expect((await generateMetadata(props)).robots).toEqual({ index: false });
  });

  it("real shops are listed, also by a server that does not say", async () => {
    for (const answer of [{ demo_shops: false }, {}]) {
      config = answer;
      expect(await listed()).toBe(true);
      expect((await generateMetadata(props)).robots).toBeUndefined();
    }
  });

  it("closed pharmacies are not offered to search engines", async () => {
    const pharmacy = async () => (await sitemap()).some((page) => page.url.endsWith("/pharmacy"));
    config = { demo_shops: false, features: { pharmacies: false } };
    expect(await pharmacy()).toBe(false);
    expect(await pharmacyMetadata()).toEqual({ title: "Pharmacies are coming soon", robots: { index: false } });
    for (const answer of [{ features: { pharmacies: true } }, {}]) {
      config = answer;
      expect(await pharmacy()).toBe(true);
      expect((await pharmacyMetadata()).robots).toBeUndefined();
    }
  });

  it("nothing is listed on a guess while the server does not answer", async () => {
    config = null;
    expect(await listed()).toBe(false);
  });
});
