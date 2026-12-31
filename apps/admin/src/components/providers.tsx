"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { SAYS_SO } from "@/lib/asking";
import { AuthProvider } from "@/lib/auth";

export function Providers({ children }: { children: ReactNode }) {
  const [client] = useState(() => new QueryClient({
    defaultOptions: {
      // A page that can't ask says so. By itself it would wait in silence, and show that there is nothing.
      queries: { ...SAYS_SO, staleTime: 10_000, retry: 1 },
      // A form that is sent without a connection says so. By itself it would wait in silence, and go out some time later.
      mutations: { networkMode: "always" },
    },
  }));
  return (
    <QueryClientProvider client={client}>
      <AuthProvider>{children}</AuthProvider>
    </QueryClientProvider>
  );
}
