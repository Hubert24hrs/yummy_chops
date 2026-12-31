"use client";

import type { RestaurantCard } from "@gudmeal/api-client";
import { ErrorState, Skeleton } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { Heart } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { RequireAuth } from "@/components/require-auth";
import { AddressPill, EmptyBlock, MerchantCard, SectionTitle } from "@/components/storefront";
import { publicApi, useApi } from "@/lib/api";
import { useLocation } from "@/lib/location";

export default function FavouritesPage() {
  return <RequireAuth><Favourites /></RequireAuth>;
}

/** The shops that somebody gave a heart, on whichever phone or computer. */
function Favourites() {
  const api = useApi();
  const profile = useQuery({ queryKey: ["profile"], queryFn: () => api.me.profile() });
  return (
    <div className="container-page pb-28 pt-6 md:pb-12">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-4xl font-black tracking-tight">Favourites</h1>
        <AddressPill />
      </div>
      <div className="mt-6">
        {profile.data ? <Shops liked={profile.data.favourite_restaurant_ids ?? []} />
          : profile.error ? <ErrorState message={profile.error.message} onRetry={() => profile.refetch()} /> : <Loading />}
      </div>
    </div>
  );
}

const GRID = "grid grid-cols-1 gap-7 md:grid-cols-2 lg:grid-cols-3";
const Loading = () => <div className={GRID}>{[0, 1, 2].map((i) => <Skeleton key={i} className="aspect-[16/10] rounded-3xl" />)}</div>;
const Cards = ({ shops }: { shops: RestaurantCard[] }) => <ul className={GRID}>{shops.map((s) => <li key={s.id}><MerchantCard card={s} /></li>)}</ul>;

function Shops({ liked }: { liked: string[] }) {
  const { area, near: here } = useLocation();
  // One that has lost its heart just now stays until the page is left: a wrong press can be put right.
  const [atFirst] = useState(liked);
  const ids = [...new Set([...liked, ...atFirst])].sort();
  const list = useQuery({
    queryKey: ["favourites", area.name, here, ids],
    queryFn: async () => {
      const ask = (some: string[], near = {}) => publicApi.catalog.restaurants({ vertical: "all", ids: some.join(","), limit: 100, ...near });
      const near = await ask(ids, here);
      // With an address the server leaves out what is too far away, but a shop in another city is still a favourite.
      const others = ids.filter((id) => !near.some((s) => s.id === id));
      return { near, far: others.length > 0 ? await ask(others) : [] };
    },
    enabled: ids.length > 0,
  });
  if (ids.length === 0) {
    return (
      <EmptyBlock icon={<Heart className="size-8" aria-hidden="true" />} title="No favourites yet"
        body="Press the heart on a shop you like, and you find it here."
        action={<Link href="/restaurants" className="inline-flex min-h-11 items-center font-semibold text-primary">Find a shop</Link>} />
    );
  }
  if (list.isPending) return <Loading />;
  if (!list.data) return <ErrorState message={list.error.message} onRetry={() => list.refetch()} />;
  const { near, far } = list.data;
  if (near.length + far.length === 0) {
    return (
      <EmptyBlock icon={<Heart className="size-8" aria-hidden="true" />} title="None of your favourites is here right now"
        body="A shop can take a break from Yummy Chops. When it is back, you find it here again." />
    );
  }
  return (
    <>
      {near.length > 0 && <Cards shops={near} />}
      {far.length > 0 && <><SectionTitle>Too far from {area.name}</SectionTitle><Cards shops={far} /></>}
    </>
  );
}
