import type { Metadata } from "next";
import { VerticalPage } from "@/components/vertical-page";

export const metadata: Metadata = {
  title: "Beauty & Skin Care delivery in Lagos and Enugu",
  description: "Skincare, hair care, make-up and fragrance from partner beauty shops in Lagos and Enugu, delivered fast.",
  alternates: { canonical: "/beauty" },
};

/** What was chosen stands in the address, so the page is drawn for each visit. */
export const dynamic = "force-dynamic";

export default function BeautyPage() {
  return <VerticalPage vertical="beauty" />;
}
