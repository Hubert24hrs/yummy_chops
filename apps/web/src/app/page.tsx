import Link from "next/link";
import { ForYou } from "@/components/for-you";
import { BeautyArt, FoodArt, GroceryArt, MarketArt, ParcelArt, PharmacyArt } from "@/components/illustrations";
import { ServiceBubbles } from "@/components/service-bubbles";
import { AddressPill, SectionTitle } from "@/components/storefront";
import { KINDS, forYou } from "@/lib/for-you";
import { safe, serverApi } from "@/lib/server-api";

export const dynamic = "force-dynamic";

/**
 * Home, kept minimal like the app's and Glovo's (ADR-0021, six services since ADR-0025): the delivery area, the six
 * services as floating bubbles on the red header (two rows of three, in the owner's order), then places near that
 * area. Nothing else: Yummy floats over every page, deals show as a "Promo" tag on the shop tiles, and
 * the business and rider sign-ups are in the footer.
 */
export default async function HomePage() {
  const lagos = await Promise.all(KINDS.map(([vertical, limit]) => safe(serverApi.catalog.restaurants({ limit, vertical, city: "lagos" }))));

  return (
    <>
      <section className="gm-hero pb-12">
        <div className="container-page pt-4 md:pt-8">
          <div className="mx-auto max-w-2xl">
            <h1 className="sr-only">Yummy Chops: order food, beauty & skin care, groceries, foodstuff and package delivery in Lagos and Enugu</h1>
            <div className="flex justify-center"><AddressPill onDark /></div>
            <ServiceBubbles
              height={372}
              bubbles={[
                { id: "food", label: "Order Food", href: "/food", art: <FoodArt />, size: 1.08 },
                { id: "pharmacy", label: "Pharmacy", href: "/pharmacy", art: <PharmacyArt /> },
                { id: "beauty", label: "Beauty & Skin Care", href: "/beauty", art: <BeautyArt /> },
                { id: "grocery", label: "Shop & Groceries", href: "/groceries", art: <GroceryArt /> },
                { id: "market", label: "Buy Foodstuff", href: "/foodstuff", art: <MarketArt /> },
                { id: "parcel", label: "Package Delivery", href: "/send", art: <ParcelArt /> },
              ]}
            />
          </div>
        </div>
      </section>

      <div className="container-page pb-10">
        <SectionTitle info="Places near you that take orders now" action={<Link href="/discover" className="text-sm font-semibold text-primary hover:underline">See all</Link>}>
          These are for you
        </SectionTitle>
        <ForYou first={forYou(lagos.map((kind) => kind.data))} />
      </div>
    </>
  );
}
