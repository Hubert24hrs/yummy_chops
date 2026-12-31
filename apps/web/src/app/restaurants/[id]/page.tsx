import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { jsonForScript } from "@/lib/json-ld";
import { safe, serverApi, shopsAreInvented } from "@/lib/server-api";
import { serviceCopy } from "@/lib/services";
import { ShopPage } from "./shop-page";

export const dynamic = "force-dynamic";

type Props = {
  params: Promise<{ id: string }>;
  /** `item`: open this dish or product straight away (links from the Discover carousel). */
  searchParams: Promise<{ item?: string | string[] }>;
};

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { id } = await params;
  const [{ data }, invented] = await Promise.all([safe(serverApi.catalog.restaurant(id)), shopsAreInvented()]);
  if (!data) return { title: "Store" };
  const r = data.restaurant;
  return {
    title: `${r.name}: order online in ${r.area}`,
    description: `${r.description} Order ${r.cuisines.length ? `${r.cuisines.join(", ")} from` : "from"} ${r.name} on Yummy Chops.`,
    alternates: { canonical: `/restaurants/${id}` },
    ...(invented ? { robots: { index: false } } : {}),
  };
}

export default async function RestaurantPage({ params, searchParams }: Props) {
  const { id } = await params;
  const { item } = await searchParams;
  const { data, error } = await safe(serverApi.catalog.restaurant(id));
  if (!data) {
    if (error?.toLowerCase().includes("not found")) notFound();
    return <div className="container-page py-16 text-center text-muted">This store is unavailable right now. Please try again shortly.</div>;
  }
  const r = data.restaurant;
  const service = serviceCopy(r.vertical);
  const food = r.vertical === "food";
  const jsonLd = {
    "@context": "https://schema.org",
    "@type": service.schemaType,
    name: r.name,
    servesCuisine: food ? r.cuisines : undefined,
    address: { "@type": "PostalAddress", streetAddress: data.address, addressLocality: r.city === "enugu" ? "Enugu" : "Lagos", addressCountry: "NG" },
    geo: { "@type": "GeoCoordinates", latitude: data.location.lat, longitude: data.location.lng },
    aggregateRating: r.rating_count ? { "@type": "AggregateRating", ratingValue: r.rating, reviewCount: r.rating_count } : undefined,
    priceRange: "₦".repeat(r.price_level),
  };

  return (
    <div>
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: jsonForScript(jsonLd) }} />
      <ShopPage read={{ detail: data, at: Date.now() }} openItemId={typeof item === "string" ? item : undefined} />
    </div>
  );
}
