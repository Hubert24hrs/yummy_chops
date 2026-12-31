import type { Metadata } from "next";
import type { ReactNode } from "react";

export const metadata: Metadata = { title: "Package label" };

export default function LabelLayout({ children }: { children: ReactNode }) {
  return children;
}
