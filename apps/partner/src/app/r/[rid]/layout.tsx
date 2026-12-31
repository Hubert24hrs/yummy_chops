"use client";

import { ApiError } from "@gudmeal/api-client";
import { Badge, EmptyState, Logo, Skeleton, cn } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import {
  BarChart3, Bell, Building2, ClipboardList, Headset, Landmark, MessageSquareWarning, Settings, ShoppingBasket, UtensilsCrossed, type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { use, type ReactNode } from "react";
import { BrowserNotices } from "@/components/browser-notices";
import { Gate } from "@/components/gate";
import { OrderBell } from "@/components/order-bell";
import { PauseOrders } from "@/components/pause-orders";
import { SoundSwitch } from "@/components/sound-switch";
import { useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { branchLine } from "@/lib/branch";
import { useSignOut } from "@/lib/browser-notices";
import { may, useComplaints, useMyShops, waitsForShop } from "@/lib/shops";
import { useSound } from "@/lib/sound";
import { shopWords } from "@/lib/words";

export default function RestaurantLayout({ children, params }: { children: ReactNode; params: Promise<{ rid: string }> }) {
  const { rid } = use(params);
  return <Gate><Shell rid={rid}>{children}</Shell></Gate>;
}

/** On a phone the row of pages is longer than the screen: the open one comes into view, wherever it stands in it. */
const intoView = (link: HTMLAnchorElement | null) => { link?.scrollIntoView?.({ inline: "center", block: "nearest" }); };

function Shell({ rid, children }: { rid: string; children: ReactNode }) {
  const api = useApi();
  const path = usePathname();
  const { user } = useAuth();
  const signOut = useSignOut();
  const sound = useSound();
  const menu = useQuery({ queryKey: ["menu", rid], queryFn: () => api.partner.menu(rid) });
  const shops = useMyShops(true);
  const mine = shops.data?.find((m) => m.restaurant.id === rid);
  const complaints = useComplaints(rid).data?.filter(waitsForShop).length ?? 0;
  const news = useQuery({ queryKey: ["unread-notices"], queryFn: () => api.me.unreadNotifications("shop"), refetchInterval: 60_000 }).data?.unread ?? 0;
  // Both answers have the shop, and the newer one counts. The list comes again every minute: that shows the end of a pause, and
  // what a colleague did on another screen.
  const [listed, withMenu] = [mine?.restaurant, menu.data?.restaurant];
  const shop = shops.dataUpdatedAt > menu.dataUpdatedAt ? listed ?? withMenu : withMenu ?? listed;
  const words = shopWords(shop?.vertical);
  const nav: [slug: string, label: string, icon: LucideIcon, needs?: string][] = [
    ["orders", "Orders", ClipboardList], ["menu", words.title, words.shop ? ShoppingBasket : UtensilsCrossed],
    ["complaints", "Complaints", MessageSquareWarning], ["insights", "Insights", BarChart3, "analytics"], ["payouts", "Payouts", Landmark, "finance"],
    ["settings", "Settings", Settings, "settings"],
    // Owners also manage the business: its ID, branches and bank account (ADR-0028).
    ...(mine?.role === "owner" ? [["business", "Business", Building2] as [string, string, LucideIcon]] : []),
    ["help", "Help", Headset],
  ];
  const isOpen = (slug: string) => path.startsWith(`/r/${rid}/${slug}`);
  /** What somebody must be allowed to do in the shop to see this page. Nothing is asked for before we know whether they are. */
  const needs = nav.find(([slug]) => isOpen(slug))?.[3];

  // The list has every shop of this person. Only our own team also opens others.
  if (shops.data && !mine && !menu.data) {
    if (menu.isPending) return <div className="p-8"><Skeleton className="h-40" /></div>;
    if (menu.error instanceof ApiError && [403, 404].includes(menu.error.status)) {
      return (
        <div className="mx-auto max-w-lg wrap-anywhere p-4 sm:p-8">
          <EmptyState title="This account has no access to this shop" body={user?.email ? `You are signed in as ${user.email}.` : undefined}
            action={<Link href="/" className="inline-flex min-h-11 items-center font-semibold text-primary-strong underline">Go to the start page</Link>} />
        </div>
      );
    }
  }

  return (
    // Mobile: header row sized to content (auto) so short pages don't stretch it; min-w-0 lets the nav scroll
    // instead of widening the page.
    <div className="grid min-h-dvh grid-cols-1 grid-rows-[auto_1fr] lg:grid-cols-[248px_1fr] lg:grid-rows-1">
      <aside className="min-w-0 border-b border-border bg-surface lg:sticky lg:top-0 lg:h-dvh lg:self-start lg:overflow-y-auto lg:border-b-0 lg:border-r">
        <div className="flex flex-wrap items-center justify-between gap-2 p-4 lg:block lg:space-y-4">
          <Logo />
          <p className="hidden text-xs font-semibold uppercase tracking-wide text-secondary lg:block">Partner</p>
          {/* Small screens (kitchen tablets, phones) hide the sidebar footer, so sign-out lives up here. */}
          <button className="-my-2 min-h-11 px-2 text-xs font-semibold text-primary disabled:opacity-60 lg:hidden" disabled={signOut.isPending} onClick={() => signOut.run()}>Sign out</button>
        </div>
        {/* The soft edge says that there is more on the right. The last page can be pushed out from under it. */}
        <div className="relative after:pointer-events-none after:absolute after:inset-y-0 after:right-0 after:w-10 after:bg-linear-to-l after:from-surface lg:after:hidden">
          <nav className="flex gap-1 overflow-x-auto pb-2 pl-2 pr-10 lg:flex-col lg:px-3" aria-label="Main">
            {nav.filter(([, , , ability]) => !ability || may(mine?.role, ability)).map(([slug, label, Icon]) => (
              <Link key={slug} href={`/r/${rid}/${slug}`} aria-current={isOpen(slug) ? "page" : undefined} ref={isOpen(slug) ? intoView : undefined}
                className={cn("flex min-h-11 shrink-0 items-center gap-2 rounded-md px-3 py-2 text-sm font-semibold",
                  isOpen(slug) ? "bg-primary-soft text-primary-strong" : "text-muted hover:bg-surface-muted hover:text-text")}>
                <Icon className="size-4" aria-hidden="true" /> {label}{" "}
                {slug === "complaints" && complaints > 0 && <Badge tone="danger">{complaints} <span className="sr-only">without an answer</span></Badge>}
              </Link>
            ))}
          </nav>
        </div>
        <div className="hidden space-y-2 border-t border-border p-4 text-xs text-muted lg:block">
          <p className="truncate">{user?.email}</p>
          <button className="min-h-11 font-semibold text-primary disabled:opacity-60" disabled={signOut.isPending} onClick={() => signOut.run()}>Sign out</button>
        </div>
      </aside>
      <div className="min-w-0">
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-border bg-background px-4 py-3 sm:px-6">
          <div className="flex min-w-0 flex-wrap items-center gap-x-4">
            <div className="min-w-0">
              <h1 className="break-words font-display text-xl">{shop?.name ?? "…"}</h1>
              <p className="text-xs text-muted">{shop ? branchLine(shop) : ""}</p>
            </div>
            {shops.data?.some((m) => m.restaurant.id !== rid) && (
              <Link href="/" className="inline-flex min-h-11 items-center text-sm font-semibold text-primary underline">Change shop</Link>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
            {shop?.status === "suspended" ? (
              // Our team did it. The orders that the shop has go on; pausing or opening would change nothing.
              <p role="status" className="flex flex-wrap items-center gap-x-3">
                <Badge tone="danger">Suspended: customers can&apos;t order</Badge>
                <Link href={`/r/${rid}/help`} className="inline-flex min-h-11 items-center text-sm font-semibold text-primary underline">Write to our team</Link>
              </p>
            ) : shop && <PauseOrders shop={shop} />}
            <SoundSwitch sound={sound} />
            <BrowserNotices />
            <Link href={`/r/${rid}/notices`} aria-current={path.startsWith(`/r/${rid}/notices`) ? "page" : undefined}
              aria-label={news ? `Notices, ${news} new` : "Notices"} className="relative grid size-11 place-items-center rounded-full hover:bg-surface-muted">
              <Bell className="size-5" aria-hidden="true" />
              {news > 0 && <span className="absolute right-2 top-2 size-3 rounded-full border-2 border-background bg-danger" aria-hidden="true" />}
            </Link>
          </div>
        </header>
        <OrderBell key={rid} rid={rid} sound={sound} />
        {shop?.status === "pending" && (
          <div role="status" className="border-b border-border bg-surface-muted px-4 py-3 text-sm sm:px-6">
            {shop.menu_restaurant_id ? (
              // A branch sells its business's one menu (ADR-0028): nothing to add before it opens.
              <p><span className="font-semibold">This branch isn&apos;t live yet.</span> It sells the {words.list} of your main
                branch: press <span className="font-semibold">Open for orders</span> when it is ready, and customers nearby
                will see it.</p>
            ) : (
              <p><span className="font-semibold">Your shop isn&apos;t live yet.</span> Add at least one {words.shop ? "product" : "item"} to
                your {words.list}, then press <span className="font-semibold">Open for orders</span>, and customers will see it.</p>
            )}
          </div>
        )}
        <div className="p-4 sm:p-6">
          {needs && shops.isPending ? <Skeleton className="h-64" />
            : needs && !may(mine?.role, needs) ? (
              <EmptyState title={may("manager", needs) ? "Only the owner and managers see this page" : "Only the owner sees this page"} />
            ) : children}
        </div>
      </div>
    </div>
  );
}
