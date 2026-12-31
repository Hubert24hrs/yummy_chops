"use client";

import type { DeliveryAddress, GeoPoint, PlaceLookup, SavedAddress } from "@gudmeal/api-client";
import { Button, Card, ErrorState, Field, Input, MapView, Skeleton, Textarea, cn } from "@gudmeal/ui";
import { useQueryClient, type UseQueryResult } from "@tanstack/react-query";
import { useState } from "react";
import { AddressText, DoorFields } from "@/components/address-fields";
import { AddressFinder, isPrecise } from "@/components/address-finder";
import { LONG_LABEL } from "@/components/order-parts";
import { Sheet } from "@/components/sheet";
import { addressLine, doorFields, doorOf, isHome } from "@/lib/address";
import { useApi } from "@/lib/api";
import { INVALID_PHONE, normaliseNigerianPhone } from "@/lib/contact-phone";
import { CITY_NAMES, nearestArea, useLocation } from "@/lib/location";
import { GOOGLE_MAPS_BROWSER_KEY } from "@/lib/maps";
import { useAction } from "@/lib/order-actions";

/** Every address this person has saved, to change or to remove (Account; checkout links here). */
export function SavedAddresses({ addresses }: { addresses: UseQueryResult<SavedAddress[]> }) {
  const [changing, setChanging] = useState<SavedAddress | null>(null);
  const [removing, setRemoving] = useState<SavedAddress | null>(null);
  const list = addresses.data;
  return (
    <Card id="addresses" className="scroll-mt-24 space-y-3 p-5">
      <h2 className="font-semibold">Saved addresses</h2>
      {list?.length ? (
        <ul className="space-y-3">
          {list.map((a) => {
            const name = a.label || addressLine(a);
            return (
              <li key={a.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-md border border-border p-3">
                <AddressText address={a} />
                <span className="flex shrink-0 gap-2">
                  <Button variant="outline" className="min-h-11" aria-label={`Change ${name}`} onClick={() => setChanging(a)}>Change</Button>
                  <Button variant="ghost" className="min-h-11 text-danger" aria-label={`Remove ${name}`} onClick={() => setRemoving(a)}>Remove</Button>
                </span>
              </li>
            );
          })}
        </ul>
      ) : list ? (
        <p className="text-sm text-muted">Addresses you use at checkout are saved here.</p>
      ) : addresses.error ? (
        <ErrorState message={addresses.error.message} onRetry={() => void addresses.refetch()} />
      ) : <Skeleton className="h-16" />}
      {changing && <AddressSheet address={changing} onClose={() => setChanging(null)} />}
      {removing && <RemoveSheet address={removing} onClose={() => setRemoving(null)} />}
    </Card>
  );
}

function RemoveSheet({ address, onClose }: { address: SavedAddress; onClose: () => void }) {
  const api = useApi();
  const qc = useQueryClient();
  const { area, setArea, usedId } = useLocation();
  const remove = useAction({
    mutationFn: () => api.me.deleteAddress(address.id),
    onSuccess: () => {
      if (usedId === address.id) setArea(area.name); // the shops stay those of its area
      qc.setQueryData<SavedAddress[]>(["addresses"], (list) => list?.filter((a) => a.id !== address.id));
      onClose();
    },
    onSettled: () => void qc.invalidateQueries({ queryKey: ["addresses"] }),
  });
  const size = cn("min-h-12", LONG_LABEL);
  return (
    <Sheet open onClose={onClose} title="Remove this address?" footer={
      <>
        <Button variant="danger" block size="lg" className={size} loading={remove.isPending} onClick={() => remove.mutate()}>Yes, remove it</Button>
        <Button variant="ghost" block size="lg" className={size} onClick={onClose}>Keep it</Button>
      </>
    }>
      <div className="space-y-3">
        <AddressText address={address} />
        {remove.error && <p role="alert" className="text-sm font-semibold text-danger">{remove.error.message}</p>}
      </div>
    </Sheet>
  );
}

/** Changes one saved address. An order that was placed with it keeps the address it was placed with. */
export function AddressSheet({ address, onClose }: { address: SavedAddress; onClose: () => void }) {
  const api = useApi();
  const qc = useQueryClient();
  const { areas, usedId, deliverTo } = useLocation();
  const { id, ...saved } = address;
  const [name, setName] = useState(saved.label ?? "");
  const [street, setStreet] = useState(saved.line1);
  /** Another place, from the search or from where this device is. */
  const [found, setFound] = useState<PlaceLookup | null>(null);
  /** Where the customer has put the pin on the map. It belongs to the place it was moved from. */
  const [pin, setPin] = useState<GeoPoint | null>(null);
  const [door, setDoor] = useState(() => doorOf(saved));
  const [instructions, setInstructions] = useState(saved.instructions ?? "");
  const [phone, setPhone] = useState(saved.contact_phone ?? "");
  const contact = normaliseNigerianPhone(phone);
  const location = pin ?? found?.place.location ?? saved.location;
  const noStreet = street.trim().length < 3;
  const badPhone = Boolean(phone.trim()) && !contact;

  const city = found?.place.city === "enugu" ? CITY_NAMES.enugu : CITY_NAMES.lagos;
  /** The whole address: it replaces the one that is saved. */
  const changed: DeliveryAddress = {
    ...saved,
    ...(found && { area: found.place.area ?? nearestArea(found.place.location, areas)?.name ?? null, city, state: city, place_id: found.place.place_id }),
    label: name.trim() || null, line1: street.trim(), location, ...doorFields(door), instructions: instructions.trim() || null, contact_phone: contact,
  };
  /** Home, or the address in use, is somewhere else now: the shops we show are the ones near it. */
  const moves = (isHome(changed) || usedId === id) && Boolean(found || pin);

  const save = useAction<SavedAddress, { address: DeliveryAddress; moves: boolean }>({
    mutationFn: (sent) => api.me.updateAddress(id, sent.address),
    onSuccess: (next, sent) => {
      qc.setQueryData<SavedAddress[]>(["addresses"], (list) => list?.map((a) => (a.id === id ? next : a)));
      if (sent.moves) deliverTo(next);
      onClose();
    },
    onSettled: () => void qc.invalidateQueries({ queryKey: ["addresses"] }),
  });

  return (
    <Sheet open onClose={onClose} title="Change this address" footer={
      <>
        {save.error && <p role="alert" className="text-sm font-semibold text-danger">{save.error.message}</p>}
        <Button block size="lg" loading={save.isPending} disabled={noStreet || badPhone || found?.serviceable === false} onClick={() => save.mutate({ address: changed, moves })}>
          Save address
        </Button>
      </>
    }>
      <div className="space-y-4">
        <Field label="Name (optional)" htmlFor="saved-name">
          <Input id="saved-name" value={name} maxLength={40} placeholder="Home, work, Mum's place" autoComplete="off" onChange={(e) => setName(e.target.value)} />
        </Field>
        <AddressFinder id="saved-find" label="Is it another place now? Find it here" onPicked={(place) => {
          setFound(place);
          setPin(null);
          setStreet(isPrecise(place) ? place.place.formatted_address : ""); // the old street is not there
        }} />
        {found && (
          <p role="status" className={cn("text-sm font-semibold", found.serviceable ? "text-success" : "text-danger")}>
            {found.serviceable ? `Yummy Chops delivers here: ${found.place.formatted_address}` : "This address is outside our delivery area for now."}
            {found.serviceable && [door.estate, door.building, door.gate, instructions].some((text) => text.trim()) && (
              <span className="block font-normal text-muted">Are the house, the gate and the instructions below still right?</span>
            )}
          </p>
        )}
        <Field label="Street address" htmlFor="saved-street" hint="For another street, find the place above, so that the pin moves too."
          error={noStreet ? "Add your street and house number so the rider can find you" : undefined}>
          <Input id="saved-street" value={street} maxLength={200} autoComplete="street-address" onChange={(e) => setStreet(e.target.value)} />
        </Field>
        <DoorFields id="saved" value={door} onChange={setDoor} />
        {GOOGLE_MAPS_BROWSER_KEY && (
          <div className="space-y-2">
            <MapView height={200} googleKey={GOOGLE_MAPS_BROWSER_KEY} pins={[{ point: location, kind: "home", label: name.trim() || "Your address" }]} onPinMoved={setPin} />
            <p className="text-sm text-muted">Drag the pin to where the rider should stop.</p>
          </div>
        )}
        <Field label="Instructions for the rider (optional)" htmlFor="saved-notes">
          <Textarea id="saved-notes" value={instructions} maxLength={300} placeholder="Landmark, or whom to call at the gate" onChange={(e) => setInstructions(e.target.value)} />
        </Field>
        <Field label="Phone number for the rider" htmlFor="saved-phone" error={badPhone ? INVALID_PHONE : undefined}>
          <Input id="saved-phone" value={phone} maxLength={20} placeholder="0803 000 0000" inputMode="tel" autoComplete="tel" onChange={(e) => setPhone(e.target.value)} />
        </Field>
      </div>
    </Sheet>
  );
}
