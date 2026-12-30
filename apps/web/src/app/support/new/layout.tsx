import type { Metadata } from "next";
import type { ReactNode } from "react";

export const metadata: Metadata = { title: "Ask our team" };

export default function AskOurTeamLayout({ children }: { children: ReactNode }) {
  return children;
}
