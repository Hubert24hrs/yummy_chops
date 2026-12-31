import type { Metadata } from "next";
import type { ReactNode } from "react";

export const metadata: Metadata = { title: "Notices" };

export default function NoticesLayout({ children }: { children: ReactNode }) {
  return children;
}
