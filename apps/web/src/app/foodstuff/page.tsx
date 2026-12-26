import type { Metadata } from "next";
import { VerticalPage } from "@/components/vertical-page";

export const metadata: Metadata = {
  title: "Buy Foodstuff: market foodstuff delivered in Lagos and Enugu",
  description: "A shopper buys your foodstuff fresh at the market: rice, garri and beans by the derica or paint, pepper, vegetables, meat, fish and soup combos, delivered to your door.",
  alternates: { canonical: "/foodstuff" },
};

/** What was chosen stands in the address, so the page is drawn for each visit. */
export const dynamic = "force-dynamic";

export default function FoodstuffPage() {
  return <VerticalPage vertical="market" />;
}
