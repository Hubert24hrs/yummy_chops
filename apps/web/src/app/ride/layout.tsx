import type { Metadata } from "next";
import type { ReactNode } from "react";

// A title of a layout takes the place of the site's template for the pages below it: they need it again.
export const metadata: Metadata = {
  title: { default: "Ride with us", template: "%s · Yummy Chops" },
  description: "Deliver with Yummy Chops in Lagos or Enugu: flexible hours, clear earnings for every delivery, and withdrawals to your bank.",
  alternates: { canonical: "/ride" },
};

export default function RideLayout({ children }: { children: ReactNode }) {
  return children;
}
