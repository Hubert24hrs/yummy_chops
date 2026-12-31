"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { AuthProvider } from "@/lib/auth";
import { CartProvider } from "@/lib/cart";
import { LocationProvider } from "@/lib/location";
import { WhereToDeliverPrompt } from "./where-to-deliver-prompt";

export function Providers({ children }: { children: ReactNode }) {
  const [client] = useState(() => new QueryClient({
    defaultOptions: {
      // Without a connection a page says so, and offers "Try again". By itself it would show that it is loading, for ever.
      queries: { staleTime: 30_000, retry: 1, refetchOnWindowFocus: false, networkMode: "always", refetchOnReconnect: true },
      // A form that is sent without a connection says so. By itself it would wait in silence, and go out some time later.
      mutations: { networkMode: "always" },
    },
  }));
  return (
    <QueryClientProvider client={client}>
      <AuthProvider>
        <LocationProvider>
          <CartProvider>
            <WhereToDeliverPrompt />
            {children}
          </CartProvider>
        </LocationProvider>
      </AuthProvider>
    </QueryClientProvider>
  );
}
