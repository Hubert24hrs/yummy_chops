import type { Metadata } from "next";
import { VerticalPage } from "@/components/vertical-page";

export const metadata: Metadata = {
  title: "Shop & Groceries: supermarket delivery in Lagos and Enugu",
  description: "Supermarket shopping without the queue: drinks, cupboard food, fresh produce, baby and household products from stores near you in Lagos and Enugu.",
  alternates: { canonical: "/groceries" },
};

/** What was chosen stands in the address, so the page is drawn for each visit. */
export const dynamic = "force-dynamic";

export default function GroceriesPage() {
  return <VerticalPage vertical="grocery" />;
}
