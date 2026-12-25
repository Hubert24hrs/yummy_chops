import type { Metadata } from "next";
import { RequireAuth } from "@/components/require-auth";
import { WalletView } from "./wallet-view";

export const metadata: Metadata = {
  title: "Yummy Chops wallet",
  description: "Your balance, your refunds and what you paid with your Yummy Chops wallet.",
  alternates: { canonical: "/wallet" },
  robots: { index: false },
};

export default function WalletPage() {
  return (
    <RequireAuth>
      <WalletView />
    </RequireAuth>
  );
}
