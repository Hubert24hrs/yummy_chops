"use client";

import { formatNaira, type RestaurantDetail } from "@gudmeal/api-client";
import { Badge } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { Bike, Clock, MapPin, ThumbsUp } from "lucide-react";
import { FavouriteHeart } from "@/components/favourite-heart";
import { GroupOrderButton } from "@/components/group-order-button";
import { OfferLine } from "@/components/offer";
import { deliveryLabel, MerchantArt, ShopBadge } from "@/components/storefront";
import { publicApi } from "@/lib/api";
import { useLocation } from "@/lib/location";
import { ratingPercent } from "@/lib/ratings";
import { serviceCopy } from "@/lib/services";
import { whyNoOrders } from "@/lib/shop-state";
import { Menu } from "./menu";
import { Shop } from "./shop";

/** Things sell out, and shops make a pause, while people choose. */
const READ_AGAIN_MS = 120_000;

/**
 * A shop and what it sells. `read`: as the server drew the page, and when that was. It is read again when somebody comes
 * back to the page and every two minutes, under the name that the cart has for it, too.
 */
export function ShopPage({ read, openItemId }: { read: { detail: RestaurantDetail; at: number }; openItemId?: string }) {
  const { id } = read.detail.restaurant;
  const { data: detail } = useQuery({
    queryKey: ["restaurant", id], queryFn: () => publicApi.catalog.restaurant(id),
    initialData: read.detail, initialDataUpdatedAt: read.at, refetchInterval: READ_AGAIN_MS, refetchOnWindowFocus: "always",
  });
  // The same question as for the lists: the shop itself comes without the way to anybody's door.
  const { area, near } = useLocation();
  const { data: [there] = [] } = useQuery({
    queryKey: ["shop-near", id, near], queryFn: () => publicApi.catalog.restaurants({ ...near, vertical: "all", ids: id }),
  });
  const r = detail.restaurant;
  const service = serviceCopy(r.vertical);
  const closed = whyNoOrders(r);
  const delivery = there && deliveryLabel(there);
  const comes = there?.delivers_to_location !== false;

  return (
    <>
      <MerchantArt card={r} className="h-40 w-full sm:h-56" initials={false} />
      <div className="container-page">
        <div className="relative -mt-10 rounded-xl border border-border bg-surface p-5 shadow-card sm:p-6">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0 flex-1 basis-64">
              <h1 className="flex flex-wrap items-center gap-3 font-display text-3xl sm:text-4xl">
                {r.name}
                {r.badge && <ShopBadge>{r.badge}</ShopBadge>}
              </h1>
              <p className="mt-1 max-w-2xl text-muted">{r.description}</p>
            </div>
            <div className="flex flex-wrap items-center justify-end gap-3">
              <span role="status">{closed ? <Badge tone={r.is_open ? "warning" : "danger"}>{closed}</Badge> : <Badge tone="success">Open now</Badge>}</span>
              <FavouriteHeart shop={r} className="border border-border" />
            </div>
          </div>
          <dl className="mt-4 flex flex-wrap gap-x-6 gap-y-2 text-sm">
            <div className="flex items-center gap-1.5">
              {r.rating > 0 && <ThumbsUp className="size-4 shrink-0 text-secondary" aria-hidden="true" />}
              <dt className="sr-only">Rating</dt>
              <dd>
                {r.rating > 0
                  ? <><strong>{ratingPercent(r.rating)}</strong> · {r.rating_count === 1 ? "1 rating" : `${r.rating_count.toLocaleString("en-NG")} ratings`}</>
                  : "New, no ratings yet"}
              </dd></div>
            {delivery && (
              <div className="flex items-center gap-1.5"><Bike className="size-4 shrink-0 text-muted" aria-hidden="true" />
                <dt className="sr-only">Delivery</dt>
                <dd>
                  <strong>{delivery}</strong>{comes && !closed && there.eta_minutes !== null && ` · ${there.eta_minutes} min`}
                  <span className="text-muted"> {comes ? "to" : "for"} {area.name}</span>
                </dd></div>
            )}
            <div className="flex items-center gap-1.5"><Clock className="size-4 text-muted" aria-hidden="true" />
              <dt className="sr-only">Preparation</dt><dd>{service.readyIn} ~{detail.avg_prep_minutes} min</dd></div>
            <div className="flex items-center gap-1.5"><MapPin className="size-4 text-muted" aria-hidden="true" />
              <dt className="sr-only">Address</dt><dd>{detail.address}</dd></div>
            {r.min_order_kobo > 0 && <div><dt className="inline text-muted">Minimum order </dt><dd className="inline">{formatNaira(r.min_order_kobo)}</dd></div>}
          </dl>
          {r.promotions?.length > 0 && (
            <ul aria-label="Offers" className="mt-4 space-y-2">
              {r.promotions.map((offer) => <li key={offer.code}><OfferLine shop={r} offer={offer} here /></li>)}
            </ul>
          )}
          {/* Group orders are for restaurants and beauty shops (ADR-0016), as long as our team has them switched on. */}
          {(detail.group_orders ?? !service.retail) && (
            <div className="mt-4">
              <GroupOrderButton shop={r} canOrder={!closed} />
            </div>
          )}
        </div>
        {service.retail ? <Shop detail={detail} openItemId={openItemId} /> : <Menu detail={detail} openItemId={openItemId} />}
      </div>
    </>
  );
}
