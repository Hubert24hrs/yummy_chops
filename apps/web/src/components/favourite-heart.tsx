"use client";

import type { CustomerProfile } from "@gudmeal/api-client";
import { cn } from "@gudmeal/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Heart } from "lucide-react";
import { useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useAction } from "@/lib/order-actions";
import { Problem } from "./order-parts";

/**
 * The heart of a shop. It lives with the account, a guest's too, so it is the same on every phone and computer. It is not
 * there while nobody is signed in: a heart that can't be kept would only seem to work.
 */
export function FavouriteHeart({ shop, className }: { shop: { id: string; name: string }; className?: string }) {
  const { user } = useAuth();
  const api = useApi();
  const qc = useQueryClient();
  const profile = useQuery({ queryKey: ["profile"], queryFn: () => api.me.profile(), enabled: Boolean(user) });
  const save = useAction<CustomerProfile, boolean>({
    mutationFn: (favourite) => api.me.setFavourite(shop.id, favourite),
    onSuccess: (_, favourite) => {
      // Only this one: another heart may have been pressed in between, and its answer may be the newer one.
      qc.setQueryData<CustomerProfile>(["profile"], (p) => {
        const others = p?.favourite_restaurant_ids?.filter((id) => id !== shop.id) ?? [];
        return p && { ...p, favourite_restaurant_ids: favourite ? [shop.id, ...others] : others };
      });
      void qc.invalidateQueries({ queryKey: ["discover-dishes"] }); // "For you" there comes from the favourites, too
    },
  });
  if (!user || !profile.data) return null;
  const on = save.isPending ? save.variables : Boolean(profile.data.favourite_restaurant_ids?.includes(shop.id));
  return (
    <>
      <button type="button" onClick={() => save.mutate(!on)} aria-label={on ? `Remove ${shop.name} from favourites` : `Add ${shop.name} to favourites`}
        className={cn("grid size-11 shrink-0 place-items-center rounded-full bg-white text-[#2A0D06] shadow", className)}>
        <Heart className={cn("size-5", on && "fill-[#E0040B] text-[#E0040B]")} aria-hidden="true" />
      </button>
      <Problem error={save.error} />
    </>
  );
}
