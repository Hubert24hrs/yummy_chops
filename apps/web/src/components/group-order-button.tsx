"use client";

import {
  ApiError, type DeliveryAddress, type Fulfillment, type GroupCreateRequest, type GroupOrder, type PlaceLookup, type RestaurantCard, type SplitMode,
} from "@gudmeal/api-client";
import { Button, Dialog, Field, Input, Select, cn } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { Users } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { AddressesProblem, DoorFields } from "@/components/address-fields";
import { AddressFinder, isPrecise } from "@/components/address-finder";
import { AreaOptions } from "@/components/area-options";
import { GroupNameField } from "@/components/growth";
import { addressLine, doorFields, NO_DOOR } from "@/lib/address";
import { useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { normaliseNigerianPhone, phoneProblem, rememberedPhone, rememberPhone } from "@/lib/contact-phone";
import { addressToStartWith, CITY_NAMES, nearestArea, useLocation } from "@/lib/location";
import { useAction } from "@/lib/order-actions";
import { possibleWay } from "@/lib/shop-state";

/** "Order with friends": start a group order at this store, then share the code. */
export function GroupOrderButton({ shop, canOrder }: { shop: Pick<RestaurantCard, "id" | "name" | "supports_delivery" | "supports_pickup">; canOrder: boolean }) {
  const api = useApi();
  const { user } = useAuth();
  const router = useRouter();
  const here = useLocation();
  const { area, areas } = here;
  const [open, setOpen] = useState(false);
  const [wanted, setWanted] = useState<Fulfillment>("delivery");
  const { way: fulfillment, missing: notOffered } = possibleWay(wanted, [shop]);
  const [split, setSplit] = useState<SplitMode>("each");
  const nameless = !user?.displayName?.trim();
  const [name, setName] = useState("");
  const [missing, setMissing] = useState(false);
  /** The saved address that the customer chose, or "new". Null until then. */
  const [chosenId, setChosenId] = useState<string | null>(null);
  const [line1, setLine1] = useState("");
  const [door, setDoor] = useState(NO_DOOR);
  const [areaName, setAreaName] = useState(area.name);
  /** The exact place, from the address search. Without it the neighbourhood's centre is used. */
  const [picked, setPicked] = useState<PlaceLookup | null>(null);
  /** The number the rider calls. The address is fixed now, so it is asked now, not after everyone has paid. */
  const [phone, setPhone] = useState("");
  const [phoneTyped, setPhoneTyped] = useState(false);
  const addresses = useQuery({ queryKey: ["addresses"], queryFn: () => api.me.addresses(), enabled: open && Boolean(user), networkMode: "always" });
  const addressId = chosenId ?? addressToStartWith(addresses.data, here)?.id ?? "new";
  // Until the customer types a number: the chosen address's, the last one used in this browser, or the account's.
  useEffect(() => {
    if (!open || phoneTyped) return;
    const chosen = addresses.data?.find((a) => a.id === addressId);
    const known = chosen?.contact_phone || rememberedPhone(user?.uid) || user?.phoneNumber;
    if (known) setPhone(known);
  }, [open, phoneTyped, addresses.data, addressId, user]);
  const contact = normaliseNigerianPhone(phone);

  const address: DeliveryAddress | null = useMemo(() => {
    if (fulfillment === "pickup" || !contact) return null;
    const saved = addresses.data?.find((a) => a.id === addressId);
    if (saved) return { ...saved, contact_phone: contact };
    if (line1.trim().length < 3) return null;
    const way = { line1: line1.trim(), ...doorFields(door), contact_phone: contact };
    if (picked) {
      const city = picked.place.city === "enugu" ? CITY_NAMES.enugu : CITY_NAMES.lagos;
      return {
        ...way, area: picked.place.area ?? nearestArea(picked.place.location, areas)?.name ?? areaName, city, state: city,
        location: picked.place.location, place_id: picked.place.place_id,
      };
    }
    const a = areas.find((x) => x.name === areaName) ?? area;
    return { ...way, area: a.name, city: CITY_NAMES[a.city], state: CITY_NAMES[a.city], location: a.location };
  }, [fulfillment, addresses.data, addressId, line1, door, areaName, area, areas, picked, contact]);

  const create = useAction<GroupOrder, GroupCreateRequest>({
    mutationFn: (group) => api.groups.create(group),
    onSuccess: (g, { delivery_address: to }) => {
      if (to?.contact_phone) rememberPhone(to.contact_phone, user?.uid);
      router.push(`/group/${g.id}`);
    },
  });

  function start() {
    if (nameless && !name.trim()) {
      setMissing(true);
      document.getElementById("group-name")?.focus();
      return;
    }
    create.mutate({ restaurant_id: shop.id, fulfillment, delivery_address: address, split_mode: split, name: nameless ? name.trim() : undefined });
  }

  if (!canOrder) return null;
  return (
    <>
      <Button variant="outline" className="min-h-11" onClick={() => setOpen(true)}>
        <Users className="size-4" aria-hidden="true" /> Order with friends
      </Button>
      {open && (
        <Dialog open onClose={() => setOpen(false)} title="Start a group order" footer={
          <Button block size="lg" loading={create.isPending} disabled={fulfillment === "delivery" && (!address || (addressId === "new" && picked?.serviceable === false))}
            onClick={start}>
            Start and get a code
          </Button>
        }>
          <div className="space-y-4">
            <p className="text-sm text-muted">Friends join with a code and add their own items. You place one order when everyone is ready.</p>
            {nameless && <GroupNameField value={name} missing={missing} onChange={(text) => { setName(text); setMissing(false); }} />}
            <div role="radiogroup" aria-label="Delivery or pickup" className="grid grid-cols-2 gap-2">
              {(["delivery", "pickup"] as const).map((f) => (
                <button key={f} type="button" role="radio" aria-checked={fulfillment === f} disabled={Boolean(notOffered[f])} onClick={() => setWanted(f)}
                  className={cn("min-h-11 rounded-md border p-2.5 text-sm font-semibold disabled:opacity-50", fulfillment === f ? "border-primary bg-primary-soft" : "border-border")}>
                  {f === "delivery" ? "Delivery" : "Pickup"}
                </button>
              ))}
            </div>
            {Object.values(notOffered).map((why) => <p key={why} className="text-sm text-muted">{why}</p>)}
            {fulfillment === "delivery" && (
              <div className="space-y-3">
                <AddressesProblem addresses={addresses} />
                <Field label="Deliver to" htmlFor="group-address">
                  <Select id="group-address" value={addressId} onChange={(e) => setChosenId(e.target.value)}>
                    {addresses.data?.map((a) => <option key={a.id} value={a.id}>{[a.label, addressLine(a)].filter(Boolean).join(" · ")}</option>)}
                    <option value="new">+ New address</option>
                  </Select>
                </Field>
                {addressId === "new" && (
                  <AddressFinder id="group-find" onPicked={(found) => {
                    setChosenId("new");
                    setPicked(found);
                    if (isPrecise(found)) setLine1(found.place.formatted_address);
                    const near = found.place.area ?? nearestArea(found.place.location, areas)?.name;
                    if (near) setAreaName(near);
                  }} />
                )}
                {picked && addressId === "new" && !picked.serviceable && (
                  <p role="status" className="text-sm font-semibold text-danger">This address is outside our delivery area for now.</p>
                )}
                {addressId === "new" && (
                  <div className="grid gap-3 sm:grid-cols-2">
                    <Field label="Street address" htmlFor="group-line1">
                      {/* Typing a new one is choosing it: saved ones that come a moment later don't take its place. */}
                      <Input id="group-line1" value={line1} onChange={(e) => { setChosenId("new"); setLine1(e.target.value); }} placeholder="12 Admiralty Way" />
                    </Field>
                    <Field label="Area" htmlFor="group-area">
                      <Select id="group-area" value={areaName} onChange={(e) => { setAreaName(e.target.value); setPicked(null); }}>
                        <AreaOptions />
                      </Select>
                    </Field>
                    <DoorFields id="group" value={door} onChange={setDoor} />
                  </div>
                )}
                <Field label="Phone number" htmlFor="group-phone" hint="The rider calls this number about the order."
                  error={phone.trim() && !contact ? phoneProblem(phone) ?? undefined : undefined}>
                  <Input id="group-phone" value={phone} onChange={(e) => { setPhoneTyped(true); setPhone(e.target.value); }}
                    placeholder="0803 000 0000" inputMode="tel" autoComplete="tel" maxLength={20} />
                </Field>
              </div>
            )}
            <div role="radiogroup" aria-label="Who pays" className="grid gap-2">
              {([["each", "Everyone pays their own share"], ["host", "I'll pay for everyone"]] as const).map(([mode, label]) => (
                <button key={mode} type="button" role="radio" aria-checked={split === mode} onClick={() => setSplit(mode)}
                  className={cn("min-h-11 rounded-md border p-2.5 text-left text-sm font-semibold", split === mode ? "border-primary bg-primary-soft" : "border-border")}>
                  {label}
                </button>
              ))}
            </div>
            {create.error && <p className="text-sm text-danger" role="alert">{create.error instanceof ApiError ? create.error.message : "Something went wrong."}</p>}
          </div>
        </Dialog>
      )}
    </>
  );
}
