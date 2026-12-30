import type { Metadata } from "next";
import type { ReactNode } from "react";

export const metadata: Metadata = { title: "Your payment" };

export default function CallbackLayout({ children }: { children: ReactNode }) {
  return children;
}
