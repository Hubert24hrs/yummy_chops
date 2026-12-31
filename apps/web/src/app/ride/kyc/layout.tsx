import type { Metadata } from "next";
import type { ReactNode } from "react";

export const metadata: Metadata = { title: "Your rider KYC" };

export default function RiderKycLayout({ children }: { children: ReactNode }) {
  return children;
}
