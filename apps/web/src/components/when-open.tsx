"use client";

import type { MerchantVertical } from "@gudmeal/api-client";
import type { ReactNode } from "react";
import { useServiceOpen } from "@/lib/closed-services";

/** What leads to a service that our team can close: pharmacies wait for a licence, and until then nothing offers medicines. */
export function WhenOpen({ vertical, children }: { vertical: MerchantVertical; children: ReactNode }) {
  return useServiceOpen(vertical) ? children : null;
}
