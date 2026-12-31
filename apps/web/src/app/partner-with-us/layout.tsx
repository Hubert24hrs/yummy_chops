import type { Metadata } from "next";
import type { ReactNode } from "react";

export const metadata: Metadata = {
  title: "Register your business",
  description: "Sell on Yummy Chops: restaurants, supermarkets, beauty stores and market shoppers in Lagos and Enugu.",
  alternates: { canonical: "/partner-with-us" },
};

export default function PartnerWithUsLayout({ children }: { children: ReactNode }) {
  return children;
}
