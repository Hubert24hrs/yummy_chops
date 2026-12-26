import type { Metadata } from "next";
import { VerticalPage } from "@/components/vertical-page";

export const metadata: Metadata = {
  title: "Order Food: food delivery in Lagos and Enugu",
  description: "Order jollof, suya, swallow, pizza, small chops and more from top-rated restaurants in Lagos and Enugu.",
  alternates: { canonical: "/food" },
};

/** What was chosen stands in the address, so the page is drawn for each visit. */
export const dynamic = "force-dynamic";

export default function FoodPage() {
  return <VerticalPage vertical="food" />;
}
