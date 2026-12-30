"use client";

import { formatWhen, type Restaurant } from "@gudmeal/api-client";
import { Badge } from "@gudmeal/ui";
import { ReasonButton } from "@/components/reason-button";
import { useApi } from "@/lib/api";

/** What our team calls a shop: a branch has the name of its business, so which one is said too. */
export const shopName = ({ name, branch_name: branch }: Pick<Restaurant, "name" | "branch_name">): string => (branch ? `${name}, ${branch} branch` : name);

export function ShopStatus({ status }: { status: string }) {
  if (status === "active") return <Badge tone="success">Active</Badge>;
  return status === "suspended" ? <Badge tone="danger">Suspended</Badge> : <Badge tone="warning">Not open yet</Badge>;
}

/** Whether it takes orders. A pause ends by itself; a shop that stopped has to start again. */
export function TakesOrders({ shop }: { shop: Restaurant }) {
  if (shop.is_accepting_orders) return <Badge tone="success">Taking orders</Badge>;
  return <Badge>{shop.paused_until ? `Paused until ${formatWhen(shop.paused_until)}` : "Not taking orders"}</Badge>;
}

/** Stops a shop, or lets it sell (again). */
export function ShopStep({ id, name, status }: { id: string; name: string; status: string }) {
  const api = useApi();
  // Each has its own key: when a colleague was faster, an open question goes away and never becomes the opposite one.
  return (
    <div tabIndex={-1} className="max-w-60 space-y-2 outline-none">
      {status === "active" ? (
        <ReasonButton key="suspend" label="Suspend" about={name} title={`Suspend ${name}?`} action="Suspend it" danger
          send={(reason) => api.admin.setRestaurantStatus(id, "suspended", reason)}>
          <p>Customers don&apos;t see it any more, and nobody can order there. Its other branches that sell the same menu are suspended too.</p>
          <p>The orders that it has already go on. The shop gets a message that it is suspended, without the reason.</p>
        </ReasonButton>
      ) : (
        <ReasonButton key="activate" label="Activate" about={name} variant="primary" title={`Activate ${name}?`} action="Activate it"
          send={(reason) => api.admin.setRestaurantStatus(id, "active", reason)}>
          <p>Customers can see it, and order there when it takes orders.</p>
          <p>{status === "suspended" ? "Branches that were suspended with it stay suspended, until you activate them too."
            : "A new shop also opens by itself, once it has something to sell and starts to take orders."}</p>
        </ReasonButton>
      )}
    </div>
  );
}
