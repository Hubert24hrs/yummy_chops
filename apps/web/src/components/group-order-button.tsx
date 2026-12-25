"use client";

import { ApiError, type DeliveryAddress, type Fulfillment, type PlaceLookup, type SplitMode } from "@gudmeal/api-client";
import { Button, Dialog, Field, Input, Select, cn } from "@gudmeal/ui";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Users } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { AddressFinder, isPrecise } from "@/components/address-finder";
import { useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { normaliseNigerianPhone, phoneProblem, rememberedPhone, rememberPhone } from "@/lib/contact-phone";
import { AREAS, CITY_NAMES, nearestArea, useLocation } from "@/lib/location";

/** "Order with friends": start a group order at this store, then share the code. */
export function GroupOrderButton({ restaurantId, canOrder }: { restaurantId: string; canOrder: boolean }) {
  const api = useApi();
  const { user } = useAuth();
  const router = useRouter();
  const { area } = useLocation();
  const [open, setOpen] = useState(false);
  const [fulfillment, setFulfillment] = useState<Fulfillment>("delivery");
  const [split, setSplit] = useState<SplitMode>("each");
  const [addressId, setAddressId] = useState("new");
  const [line1, setLine1] = useState("");
  const [areaName, setAreaName] = useState(area.name);
  /** The exact place, from the address search. Without it the neighbourhood's centre is used. */
  const [picked, setPicked] = useState<PlaceLookup | null>(null);
  /** The number the rider calls. The address is fixed now, so it is asked now, not after everyone has paid. */
  const [phone, setPhone] = useState("");
  const [phoneTyped, setPhoneTyped] = useState(false);
  const addresses = useQuery({ queryKey: ["addresses"], queryFn: () => api.me.addresses(), enabled: open && Boolean(user) });
  useEffect(() => {
    if (addresses.data?.length && addressId === "new") setAddressId(addresses.data[0]!.id);
  }, [addresses.data, addressId]);
  // Until the customer types a number: the chosen address's, the last one used in this browser, or the account's.
  useEffect(() => {
    if (!open || phoneTyped) return;
    const chosen = addresses.data?.find((a) => a.id === addressId);
    const known = chosen?.contact_phone || rememberedPhone() || user?.phoneNumber;
    if (known) setPhone(known);
  }, [open, phoneTyped, addresses.data, addressId, user]);
  const contact = normaliseNigerianPhone(phone);

  const address: DeliveryAddress | null = useMemo(() => {
    if (fulfillment === "pickup" || !contact) return null;
    const saved = addresses.data?.find((a) => a.id === addressId);
    if (saved) return { ...saved, contact_phone: contact };
    if (line1.trim().length < 3) return null;
    if (picked) {
      const city = picked.place.city === "enugu" ? CITY_NAMES.enugu : CITY_NAMES.lagos;
      return {
        line1: line1.trim(), area: picked.place.area ?? nearestArea(picked.place.location)?.name ?? areaName, city, state: city,
        location: picked.place.location, place_id: picked.place.place_id, contact_phone: contact,
      };
    }
    const a = AREAS.find((x) => x.name === areaName) ?? area;
    return { line1: line1.trim(), area: a.name, city: CITY_NAMES[a.city], state: CITY_NAMES[a.city], location: a.location, contact_phone: contact };
  }, [fulfillment, addresses.data, addressId, line1, areaName, area, picked, contact]);

  const create = useMutation({
    mutationFn: () => api.groups.create({ restaurant_id: restaurantId, fulfillment, delivery_address: address, split_mode: split }),
    onSuccess: (g) => {
      if (address && contact) rememberPhone(contact);
      router.push(`/group/${g.id}`);
    },
  });

  if (!canOrder) return null;
  return (
    <>
      <Button variant="outline" onClick={() => setOpen(true)}>
        <Users className="size-4" aria-hidden="true" /> Order with friends
      </Button>
      {open && (
        <Dialog open onClose={() => setOpen(false)} title="Start a group order" footer={
          <Button block size="lg" loading={create.isPending} disabled={fulfillment === "delivery" && (!address || (addressId === "new" && picked?.serviceable === false))} onClick={() => create.mutate()}>
            Start and get a code
          </Button>
        }>
          <div className="space-y-4">
            <p className="text-sm text-muted">Friends join with a code and add their own items. You place one order when everyone is ready.</p>
            <div role="radiogroup" aria-label="Delivery or pickup" className="grid grid-cols-2 gap-2">
              {(["delivery", "pickup"] as const).map((f) => (
                <button key={f} type="button" role="radio" aria-checked={fulfillment === f} onClick={() => setFulfillment(f)}
                  className={cn("rounded-md border p-2.5 text-sm font-semibold", fulfillment === f ? "border-primary bg-primary-soft" : "border-border")}>
                  {f === "delivery" ? "Delivery" : "Pickup"}
                </button>
              ))}
            </div>
            {fulfillment === "delivery" && (
              <div className="space-y-3">
                <Field label="Deliver to" htmlFor="group-address">
                  <Select id="group-address" value={addressId} onChange={(e) => setAddressId(e.target.value)}>
                    {addresses.data?.map((a) => <option key={a.id} value={a.id}>{a.label ? `${a.label} — ` : ""}{a.line1}, {a.area}</option>)}
                    <option value="new">+ New address</option>
                  </Select>
                </Field>
                {addressId === "new" && (
                  <AddressFinder id="group-find" onPicked={(found) => {
                    setPicked(found);
                    if (isPrecise(found)) setLine1(found.place.formatted_address);
                    const near = found.place.area ?? nearestArea(found.place.location)?.name;
                    if (near) setAreaName(near);
                  }} />
                )}
                {picked && addressId === "new" && !picked.serviceable && (
                  <p role="status" className="text-sm font-semibold text-danger">This address is outside our delivery area for now.</p>
                )}
                {addressId === "new" && (
                  <div className="grid gap-3 sm:grid-cols-2">
                    <Field label="Street address" htmlFor="group-line1">
                      <Input id="group-line1" value={line1} onChange={(e) => setLine1(e.target.value)} placeholder="12 Admiralty Way" />
                    </Field>
                    <Field label="Area" htmlFor="group-area">
                      <Select id="group-area" value={areaName} onChange={(e) => { setAreaName(e.target.value); setPicked(null); }}>
                        {(["lagos", "enugu"] as const).map((city) => (
                          <optgroup key={city} label={CITY_NAMES[city]}>
                            {AREAS.filter((a) => a.city === city).map((a) => <option key={a.name}>{a.name}</option>)}
                          </optgroup>
                        ))}
                      </Select>
                    </Field>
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
                  className={cn("rounded-md border p-2.5 text-left text-sm font-semibold", split === mode ? "border-primary bg-primary-soft" : "border-border")}>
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
