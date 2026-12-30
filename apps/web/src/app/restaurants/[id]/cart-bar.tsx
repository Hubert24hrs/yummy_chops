"use client";

import { Button, Price } from "@gudmeal/ui";
import { useCart } from "@/lib/cart";

/** The way to the cart while people choose. On a phone it stands above the bottom menu (`BottomNav`), which goes away at `md`. */
export function CartBar() {
  const { count, subtotalKobo } = useCart();
  if (count === 0) return null;
  return (
    <div className="fixed inset-x-0 bottom-[calc(5rem_+_env(safe-area-inset-bottom))] z-20 px-4 md:bottom-4 lg:hidden">
      <a href="/cart" className="block">
        <Button block size="lg">View cart · {count} · <Price kobo={subtotalKobo} /></Button>
      </a>
    </div>
  );
}
