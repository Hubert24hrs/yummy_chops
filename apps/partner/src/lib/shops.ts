import type { Complaint } from "@gudmeal/api-client";
import { useQuery } from "@tanstack/react-query";
import { useApi } from "./api";

/** The shops and branches of this person, and what they are there. `keepsAsking`: for a page that stays open for days, also
 * behind other tabs: a colleague pauses a shop or opens it again. A new branch or role is in it once the sign-in has renewed
 * itself, within the hour. */
export function useMyShops(keepsAsking = false) {
  const api = useApi();
  return useQuery({
    queryKey: ["my-restaurants"], queryFn: () => api.partner.restaurants(), networkMode: "always", refetchOnReconnect: true,
    refetchInterval: (query) => keepsAsking && (query.state.data ? 60_000 : 15_000), refetchIntervalInBackground: true,
  });
}

/** What each role may do in a shop. The server decides it (RESTAURANT_ABILITIES in security/rbac.py; shops.test.ts compares
 * the two), but its list of shops only names the role. */
export const ABILITIES: Record<string, readonly string[]> = {
  owner: ["orders", "menu", "settings", "finance", "analytics"],
  manager: ["orders", "menu", "settings", "analytics"],
  staff: ["orders", "menu_availability"],
};

/** Whether the server lets this role do it, so that a page offers nothing that ends in a refusal. A role that is not known,
 * or not known yet, hides nothing. */
export const may = (role: string | undefined, ability: string) => ABILITIES[role ?? ""]?.includes(ability) ?? true;

/** What customers complained about at this shop, for the page and for the number in the menu of every page. */
export function useComplaints(rid: string) {
  const api = useApi();
  return useQuery({ queryKey: ["complaints", rid], queryFn: () => api.partner.complaints(rid), refetchInterval: 120_000 });
}

/** The shop has not told our team yet what happened, and still can. */
export const waitsForShop = (complaint: Complaint) => complaint.can_reply && !complaint.shop_response;
