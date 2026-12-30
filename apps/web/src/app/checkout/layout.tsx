import type { Metadata } from "next";
import type { ReactNode } from "react";

// A title of a layout takes the place of the site's template for the pages below it: they need it again.
export const metadata: Metadata = { title: { default: "Checkout", template: "%s · Yummy Chops" } };

export default function CheckoutLayout({ children }: { children: ReactNode }) {
  return children;
}
