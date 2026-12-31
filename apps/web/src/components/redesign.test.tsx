import type { RestaurantCard } from "@gudmeal/api-client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const push = vi.fn();
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: null }) }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, back: vi.fn(), replace: vi.fn() }),
  usePathname: () => "/",
  useSearchParams: () => new URLSearchParams(),
}));

const { ServiceBubbles } = await import("./service-bubbles");
const { routeForScreen } = await import("@/app/assistant/chat");
const { BrandTile, deliveryLabel, MerchantCard } = await import("./storefront");
const { RestaurantCard: ShopCard } = await import("./restaurant-card");
const { ratingPercent } = await import("@/lib/ratings");

const card = (over: Partial<RestaurantCard> = {}): RestaurantCard => ({
  id: "r1", vertical: "food", city: "lagos", promotions: [], name: "Jollof Junction", slug: "jj", description: "",
  cuisines: ["Nigerian"], tags: [], image_url: null, cover_url: null, area: "Lekki", rating: 4.7, rating_count: 100,
  price_level: 2, is_open: true, is_accepting_orders: true, is_featured: false, next_opening_at: null, distance_km: 2,
  eta_minutes: 30, delivery_fee_kobo: 90_000, min_order_kobo: 0, supports_delivery: true, supports_pickup: true,
  delivers_to_location: true, ...over,
});

const show = (what: ReactNode) => render(<QueryClientProvider client={new QueryClient()}>{what}</QueryClientProvider>);

describe("service bubbles", () => {
  beforeEach(() => push.mockClear());
  afterEach(cleanup);
  const bubbles = [
    { id: "food", label: "Order Food", href: "/food", art: <svg /> },
    { id: "beauty", label: "Beauty & Skin Care", href: "/beauty", art: <svg /> },
    { id: "parcel", label: "Package Delivery", href: "/send", art: <svg /> },
  ];

  it("renders each service as a real link (keyboard and search-engine friendly)", () => {
    render(<ServiceBubbles bubbles={bubbles} />);
    expect(screen.getByRole("link", { name: "Order Food" }).getAttribute("href")).toBe("/food");
    expect(screen.getByRole("link", { name: "Beauty & Skin Care" }).getAttribute("href")).toBe("/beauty");
    expect(screen.getByRole("link", { name: "Package Delivery" }).getAttribute("href")).toBe("/send");
  });

  it("shows six services in two rows, each a link to its page", () => {
    const six = [
      { id: "food", label: "Order Food", href: "/food", art: <svg /> },
      { id: "pharmacy", label: "Pharmacy", href: "/pharmacy", art: <svg /> },
      { id: "beauty", label: "Beauty & Skin Care", href: "/beauty", art: <svg /> },
      { id: "grocery", label: "Shop & Groceries", href: "/groceries", art: <svg /> },
      { id: "market", label: "Buy Foodstuff", href: "/foodstuff", art: <svg /> },
      { id: "parcel", label: "Package Delivery", href: "/send", art: <svg /> },
    ];
    render(<ServiceBubbles bubbles={six} height={372} />);
    expect(screen.getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual(["/food", "/pharmacy", "/beauty", "/groceries", "/foodstuff", "/send"]);
    fireEvent.click(screen.getByRole("link", { name: "Buy Foodstuff" }));
    expect(push).toHaveBeenCalledWith("/foodstuff");
    // Long names wrap to two even lines instead of covering the next bubble; "&" never starts a line.
    const label = screen.getByRole("link", { name: "Beauty & Skin Care" }).lastElementChild as HTMLElement;
    expect(label.textContent).toBe("Beauty & Skin Care");
    expect(label.className).toContain("text-balance");
    expect(label.className).not.toContain("whitespace-nowrap");
  });

  it("a tap opens the service, a drag does not", () => {
    render(<ServiceBubbles bubbles={bubbles} />);
    const food = screen.getByRole("link", { name: "Order Food" });
    fireEvent.click(food);
    expect(push).toHaveBeenCalledWith("/food");

    push.mockClear();
    const parcel = screen.getByRole("link", { name: "Package Delivery" });
    parcel.setPointerCapture = () => undefined;
    fireEvent.pointerDown(parcel, { pointerId: 7, button: 0, clientX: 100, clientY: 100 });
    fireEvent.pointerMove(parcel, { pointerId: 7, clientX: 160, clientY: 150 });
    fireEvent.pointerUp(parcel, { pointerId: 7, clientX: 160, clientY: 150 });
    fireEvent.click(parcel);
    expect(push).not.toHaveBeenCalled();
  });
});

describe("Yummy navigation and store labels", () => {
  it("maps open_screen cards to website routes", () => {
    expect(routeForScreen("parcel")).toBe("/send");
    expect(routeForScreen("food", { category: "local" })).toBe("/food?category=local");
    expect(routeForScreen("beauty", { category: "makeup" })).toBe("/beauty?category=makeup");
    expect(routeForScreen("grocery")).toBe("/groceries");
    expect(routeForScreen("pharmacy", { category: "pain" })).toBe("/pharmacy?category=pain");
    expect(routeForScreen("market", { category: "combos" })).toBe("/foodstuff?category=combos");
    expect(routeForScreen("merchant", { merchant_id: "b-shea" })).toBe("/restaurants/b-shea");
    expect(routeForScreen("order", { order_id: "o1" })).toBe("/orders/o1");
    expect(routeForScreen("profile")).toBe("/account");
    expect(routeForScreen("merchant")).toBeNull();
  });

  it("formats ratings and delivery fees like the app", () => {
    expect(ratingPercent(4.8)).toBe("96%");
    expect(deliveryLabel(card())).toBe("₦900 delivery");
    expect(deliveryLabel(card({ delivery_fee_kobo: 0 }))).toBe("Free delivery");
    expect(deliveryLabel(card({ delivers_to_location: false }))).toBe("Pickup only");
    expect(deliveryLabel(card({ delivery_fee_kobo: null }))).toBe("");
  });

  it("the code of an offer stands on every card of the shop, with what the delivery costs", () => {
    const offer = { promotions: [{ code: "JOLLOF20", label: "20% off, up to ₦2,000" }] };
    for (const Card of [MerchantCard, ShopCard, BrandTile]) {
      show(<Card card={card(offer)} />);
      expect(screen.getByText("Code: JOLLOF20")).toBeTruthy();
      cleanup();
      show(<Card card={card()} />);
      expect(screen.getByRole("link").textContent).toContain("₦900 delivery");
      expect(screen.queryByText(/^Code/)).toBeNull();
      cleanup();
    }
  });

  it("every card shows a rating in the same way", () => {
    for (const Card of [MerchantCard, ShopCard]) {
      show(<Card card={card()} />);
      expect(screen.getByRole("link").textContent).toContain("94%");
      expect(screen.getByRole("link").textContent).not.toContain("4.7");
      cleanup();
    }
  });

  it("a shop nobody has rated yet is new, not the worst one", () => {
    expect(ratingPercent(0)).toBe("New");
    show(<MerchantCard card={card({ rating: 0, rating_count: 0 })} />);
    expect(screen.getByRole("link").textContent).toContain("New");
    expect(screen.getByRole("link").textContent).not.toContain("0%");
    cleanup();
    show(<ShopCard card={card({ rating: 0, rating_count: 0 })} />);
    expect(screen.getByRole("link").textContent).toContain("New");
    expect(screen.getByRole("link").textContent).not.toContain("0.0");
    cleanup();
  });

  it("a shop that makes a pause says when it is back, and is never called closed", () => {
    vi.useFakeTimers({ now: new Date("2026-12-25T12:30:00Z") });
    const paused = { is_accepting_orders: false, paused_until: "2026-12-25T13:30:00Z" };
    for (const one of [<MerchantCard key="1" card={card(paused)} />, <ShopCard key="2" card={card(paused)} />, <BrandTile key="3" card={card(paused)} />]) {
      show(one);
      expect(screen.getByText("Not taking orders right now, back at 2:30 PM")).toBeTruthy();
      expect(document.body.textContent).not.toMatch(/closed/i);
      cleanup();
    }
    for (const Card of [MerchantCard, BrandTile]) {
      show(<Card card={card({ is_open: false, next_opening_at: "2026-12-26T07:00:00Z" })} />);
      expect(screen.getByText("Closed · opens 8:00 AM")).toBeTruthy();
      cleanup();
    }
    show(<BrandTile card={card()} />); // open: what the delivery costs, as before
    expect(screen.getByRole("link").textContent).toContain("₦900 delivery");
    cleanup();
    vi.useRealTimers();
  });
});
