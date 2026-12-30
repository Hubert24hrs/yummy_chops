import type { Metadata } from "next";
import type { ReactNode } from "react";

// A title of a layout takes the place of the site's template for the pages below it: they need it again.
export const metadata: Metadata = {
  title: { default: "Support", template: "%s · Yummy Chops" },
  description: "Chat with Yummy, talk to a person, or reach Yummy Chops support. Answers about refunds, payments and delivery codes.",
  alternates: { canonical: "/support" },
};

export default function SupportLayout({ children }: { children: ReactNode }) {
  return children;
}
