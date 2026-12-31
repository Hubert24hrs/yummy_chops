"use client";

import { formatWhen, type Restaurant } from "@gudmeal/api-client";
import { Badge, Button, EmptyState, ErrorState, Logo, Skeleton } from "@gudmeal/ui";
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { Gate } from "@/components/gate";
import { NewBusiness } from "@/components/new-business";
import { OrderBell } from "@/components/order-bell";
import { SoundSwitch } from "@/components/sound-switch";
import { useAuth } from "@/lib/auth";
import { branchLine } from "@/lib/branch";
import { useSignOut } from "@/lib/browser-notices";
import { useMyShops } from "@/lib/shops";
import { useSound } from "@/lib/sound";

export default function Home() {
  return <Gate><Pick /></Gate>;
}

/** Why customers can't order there, in the words of the shop's own pages. */
function notOpen(shop: Restaurant): string | null {
  if (shop.status === "suspended") return "Suspended";
  if (shop.status === "pending") return "Not open for orders yet";
  if (shop.is_accepting_orders) return null;
  return shop.paused_until ? `Paused until ${formatWhen(shop.paused_until)}` : "Paused";
}

function Pick() {
  const router = useRouter();
  const { user } = useAuth();
  const signOut = useSignOut();
  const sound = useSound();
  const mine = useMyShops();
  useEffect(() => {
    if (mine.data?.length === 1) router.replace(`/r/${mine.data[0]!.restaurant.id}/orders`);
  }, [mine.data, router]);
  if (mine.isLoading || mine.data?.length === 1) return <div className="p-8"><Skeleton className="h-40" /></div>;
  if (!mine.data) {
    return <div className="mx-auto max-w-lg p-8"><ErrorState message={mine.error?.message ?? "Unavailable"} onRetry={() => mine.refetch()} /></div>;
  }
  const leave = <Button variant="outline" className="min-h-11" loading={signOut.isPending} onClick={() => signOut.run()}>Sign out</Button>;
  if (!mine.data.length) {
    const account = user?.email ? `You are signed in as ${user.email}. ` : "";
    return (
      <div className="mx-auto max-w-lg wrap-anywhere p-4 sm:p-8">
        <EmptyState title="No shop or restaurant is linked to this account"
          body={`${account}Sign in with the account that the shop applied with. If you work there, its owner can ask our team under Help to add you.`}
          action={<>{leave}<NewBusiness /></>} />
      </div>
    );
  }
  return (
    <>
      <OrderBell sound={sound} />
      <div className="mx-auto max-w-lg space-y-3 p-4 sm:p-8">
        <div className="flex flex-wrap items-center justify-between gap-2"><Logo />{leave}</div>
        <h1 className="font-display text-2xl">Choose a shop or branch</h1>
        <SoundSwitch sound={sound} />
        {mine.data.map(({ restaurant, role }) => {
          const closed = notOpen(restaurant);
          return (
            <button key={restaurant.id} onClick={() => router.push(`/r/${restaurant.id}/orders`)}
              className="flex w-full items-center justify-between gap-3 rounded-lg border border-border bg-surface p-4 text-left hover:border-primary">
              <span className="min-w-0">
                <span className="block font-semibold">{restaurant.name}</span>
                {/* Branches of one business share its name: the branch and area tell them apart (ADR-0028). */}
                <span className="block truncate text-sm text-muted">{branchLine(restaurant)}</span>
                {closed && <Badge tone={restaurant.status === "suspended" ? "danger" : "warning"} className="mt-1">{closed}</Badge>}
              </span>
              <span className="shrink-0 text-sm capitalize text-muted">{role}</span>
            </button>
          );
        })}
      </div>
    </>
  );
}
