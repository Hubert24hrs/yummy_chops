"use client";

import { cn } from "@gudmeal/ui";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { use, type ReactNode } from "react";

/** Above the board and the list of finished orders: the way from one to the other. */
export default function OrdersLayout({ children, params }: { children: ReactNode; params: Promise<{ rid: string }> }) {
  const board = `/r/${use(params).rid}/orders`;
  const path = usePathname();
  return (
    <div className="space-y-4">
      <nav aria-label="Orders" className="flex gap-1">
        {[{ name: "Now", href: board }, { name: "Finished", href: `${board}/finished` }].map(({ name, href }) => (
          <Link key={href} href={href} aria-current={path === href ? "page" : undefined}
            className={cn("flex min-h-11 items-center rounded-full px-5 text-sm font-semibold",
              path === href ? "bg-primary-soft text-primary-strong" : "text-muted hover:bg-surface-muted hover:text-text")}>
            {name}
          </Link>
        ))}
      </nav>
      {children}
    </div>
  );
}
