import type { Metadata } from "next";
import { VerticalPage } from "@/components/vertical-page";
import { pharmaciesClosed } from "@/lib/server-api";

/** While pharmacies are closed the page offers no medicines, in its text or to search engines. */
export async function generateMetadata(): Promise<Metadata> {
  if (await pharmaciesClosed()) return { title: "Pharmacies are coming soon", robots: { index: false } };
  return {
    title: "Pharmacy delivery in Lagos and Enugu",
    description: "Pain relief, cold and flu care, vitamins, first aid and baby care from partner pharmacies near you in Lagos and Enugu. Over-the-counter products only.",
    alternates: { canonical: "/pharmacy" },
  };
}

/** What was chosen stands in the address, so the page is drawn for each visit. */
export const dynamic = "force-dynamic";

export default function PharmacyPage() {
  return <VerticalPage vertical="pharmacy" />;
}
