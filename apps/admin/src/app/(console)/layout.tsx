"use client";

import { Logo, Skeleton, cn } from "@gudmeal/ui";
import {
  Bike, Bot, ClipboardCheck, FileSpreadsheet, Gauge, Gift, Landmark, LifeBuoy, ListChecks, ListOrdered, ReceiptText, ScrollText, Settings2, ShieldCheck, Store, Truck, Undo2,
  UserCog, Users, Warehouse,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";
import { EmergencyBanner } from "@/components/emergency-banner";
import { Gate } from "@/components/gate";
import { useAuth } from "@/lib/auth";
import { useMe } from "@/lib/can";
import { roleNames } from "@/lib/roles";

/** Each page with the permission it needs (`ROLE_PERMISSIONS` in the API's security/rbac.py): staff see only their own. */
const NAV = [
  ["/", "Overview", Gauge, "orders:read_all"], ["/orders", "Orders", ListOrdered, "orders:read_all"],
  ["/applications", "Verification", ClipboardCheck, "applications:review"], ["/rider-kyc", "Rider KYC", ShieldCheck, "applications:review"],
  ["/restaurants", "Restaurants and shops", Store, "restaurants:manage"], ["/riders", "Riders", Bike, "riders:manage"],
  ["/customers", "Customers", Users, "users:read"],
  ["/refunds", "Refunds", Undo2, "refunds:request"], ["/payments", "Payments", ReceiptText, "payments:read"],
  ["/finance", "Finance", Landmark, "ledger:read"], ["/carriers", "Carrier payouts", Truck, "payouts:approve"],
  ["/checks", "Checks", ListChecks, "ledger:read"], ["/report", "Report", FileSpreadsheet, "ledger:read"],
  ["/hubs", "Hubs", Warehouse, "hubs:operate"], ["/growth", "Growth", Gift, "analytics:read"],
  ["/support", "Support", LifeBuoy, "support:manage"], ["/ai", "AI agents", Bot, "ai:monitor"],
  ["/config", "Configuration", Settings2, "config:read"], ["/team", "Team", UserCog, "users:manage_roles"], ["/audit", "Audit log", ScrollText, "audit:read"],
] as const;

export default function ConsoleLayout({ children }: { children: ReactNode }) {
  return <Gate><Shell>{children}</Shell></Gate>;
}

function Shell({ children }: { children: ReactNode }) {
  const path = usePathname();
  const router = useRouter();
  const { signOut } = useAuth();
  const me = useMe();
  const isStaff = me.data?.permissions.length;
  // Until that is known there is neither a menu nor a page: it would ask for what the server refuses. When it can't be
  // found out there is all of it, and each page says what it can't read.
  const nav = me.data ? NAV.filter(([, , , needs]) => me.data.permissions.includes(needs)) : me.isFetched ? NAV : [];
  // Someone who may not open the overview (a hub agent, say) starts on their own first page.
  const start = me.data && nav.length > 0 && !nav.some(([href]) => href === "/") ? nav[0]![0] : null;
  const elsewhere = path === "/" ? start : null;
  useEffect(() => { if (elsewhere) router.replace(elsewhere); }, [elsewhere, router]);

  return (
    // Mobile: header row sized to content (auto) so short pages don't stretch it; min-w-0 lets the nav scroll
    // instead of widening the page.
    <div className="grid min-h-dvh grid-cols-1 grid-rows-[auto_1fr] lg:grid-cols-[248px_1fr] lg:grid-rows-1">
      <aside className="min-w-0 border-b border-border bg-text text-background lg:sticky lg:top-0 lg:h-dvh lg:self-start lg:overflow-y-auto lg:border-b-0">
        <div className="flex flex-wrap items-center justify-between gap-2 p-4">
          <Logo surface="inverse" />
          {/* Small screens hide the sidebar footer, so sign-out lives in the header there. */}
          <button className="-my-2 min-h-11 px-2 text-xs font-semibold text-accent lg:hidden" onClick={() => signOut()}>Sign out</button>
        </div>
        <nav className="flex gap-1 overflow-x-auto px-2 pb-3 lg:flex-col" aria-label="Command Centre">
          {nav.map(([href, label, Icon]) => {
            const active = href === "/" ? path === "/" : path.startsWith(href);
            return (
              <Link key={href} href={href} aria-current={active ? "page" : undefined}
                className={cn("flex min-h-11 shrink-0 items-center gap-2 rounded-md px-3 py-2 text-sm font-medium lg:min-h-0",
                  active ? "bg-primary text-on-primary" : "text-background/70 hover:bg-white/10 hover:text-background")}>
                <Icon className="size-4" aria-hidden="true" /> {label}
              </Link>
            );
          })}
        </nav>
        <div className="hidden px-4 pb-4 text-xs text-background/60 lg:block">
          <p className="truncate">{me.data?.email}</p>
          <p>{me.data && roleNames(me.data.roles)}</p>
          <button className="mt-2 font-semibold text-accent" onClick={() => signOut()}>Sign out</button>
        </div>
      </aside>
      <main className="min-w-0 p-4 sm:p-6">
        <EmergencyBanner />
        {!me.isFetched ? <Skeleton className="h-96" /> : me.data && !isStaff ? (
          <p role="alert" className="rounded-md bg-accent-soft p-4 text-sm">This account has no Command Centre permissions. Ask an administrator to give it a role on the Team page.</p>
        ) : elsewhere ? null : children}
      </main>
    </div>
  );
}
