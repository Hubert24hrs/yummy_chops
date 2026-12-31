"use client";

import type { CustomerProfile, GeoPoint, IfUnavailable, PlaceLookup, SavedAddress } from "@gudmeal/api-client";
import { Button, Card, Field, Input, MapView, Skeleton, Toggle } from "@gudmeal/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { UserRound } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { AddressText } from "@/components/address-fields";
import { isPrecise } from "@/components/address-finder";
import { ConfirmEmail } from "@/components/confirm-email";
import { DeleteAccount } from "@/components/delete-account";
import { GuestOrders } from "@/components/guest-orders";
import { IfUnavailableChoice } from "@/components/if-unavailable";
import { NoticeChoices } from "@/components/notice-choices";
import { Problem } from "@/components/order-parts";
import { RequireAuth } from "@/components/require-auth";
import { SaveAccountButtons } from "@/components/save-account";
import { AddressSheet, SavedAddresses } from "@/components/saved-addresses";
import { WaysToSignIn } from "@/components/ways-to-sign-in";
import { WhatsAppConnect } from "@/components/whatsapp-connect";
import { isHome } from "@/lib/address";
import { useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { INVALID_PHONE, normaliseNigerianPhone, rememberedPhone, rememberPhone } from "@/lib/contact-phone";
import { CITY_NAMES, nearestArea, useLocation } from "@/lib/location";
import { GOOGLE_MAPS_BROWSER_KEY } from "@/lib/maps";
import { useAction } from "@/lib/order-actions";
import { DealsSheet, NameSheet, PaymentsSheet } from "./sheets";

export default function AccountPage() {
  return <RequireAuth><Account /></RequireAuth>;
}

const split = (s: string) => s.split(",").map((x) => x.trim()).filter(Boolean);

function Account() {
  const api = useApi();
  const { user, isGuest, signOut } = useAuth();
  const profile = useQuery({ queryKey: ["profile"], queryFn: () => api.me.profile() });
  const addresses = useQuery({ queryKey: ["addresses"], queryFn: () => api.me.addresses(), networkMode: "always" });
  const download = useAction({
    mutationFn: async () => {
      const data = await api.request<unknown>("GET", "/v1/me/export");
      const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
      Object.assign(document.createElement("a"), { href: url, download: "yummy-chops-my-data.json" }).click();
      URL.revokeObjectURL(url);
    },
  });

  const name = user?.displayName?.trim() ?? "";
  const initial = Array.from(name || user?.email || "")[0]?.toUpperCase();
  const [sheet, setSheet] = useState<"name" | "deals" | "payments" | null>(null);
  const [renamed, setRenamed] = useState(false);
  const close = () => setSheet(null);

  // A link to a part of this page (`/account#notices`) comes before that part is there: the browser stayed at the top.
  const drawn = Boolean(profile.data || profile.error) && Boolean(addresses.data || addresses.error);
  useEffect(() => {
    const part = window.location.hash.slice(1);
    if (drawn && part) document.getElementById(part)?.scrollIntoView?.();
  }, [drawn]);

  return (
    <div className="pb-28 md:pb-12">
      <div className="bg-gradient-to-b from-[#F25C22] to-primary pb-10 pt-6 text-white">
        <div className="container-page max-w-3xl">
          <div className="flex justify-end">
            <Link href="/support" className="inline-flex min-h-11 items-center rounded-full bg-secondary px-4 text-sm font-bold text-on-secondary">Help</Link>
          </div>
          <div className="mt-2 flex items-center gap-4">
            <span className="grid size-16 shrink-0 place-items-center rounded-full bg-[#FDE7E6] text-3xl font-extrabold text-[#B3050B]" aria-hidden="true">
              {initial ?? <UserRound className="size-8" />}
            </span>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-x-3">
                <h1 className="min-w-0 break-words text-2xl font-black">{name || "Your profile"}</h1>
                <button type="button" aria-label={name ? "Change your name" : undefined} onClick={() => { setRenamed(false); setSheet("name"); }}
                  className="min-h-11 rounded-full bg-secondary px-4 text-sm font-bold text-on-secondary">
                  {name ? "Change" : "Add your name"}
                </button>
              </div>
              <p className="break-words text-sm text-white/90">
                {isGuest ? "Save your account to keep your orders on any device." : user?.email ?? user?.phoneNumber}
              </p>
            </div>
          </div>
        </div>
      </div>
      <div className="container-page -mt-5 max-w-3xl space-y-6 rounded-t-3xl bg-background pt-5">
        {renamed && <p role="status" className="rounded-md bg-secondary-soft p-3 text-sm font-semibold text-secondary">Your name is saved.</p>}
        {isGuest && (
          <Card className="space-y-3 p-5">
            <h2 className="text-xl font-black">Save your account</h2>
            <p className="text-sm text-muted">
              You keep your orders, addresses and points, and can sign in on any device. Nothing changes in your cart.
            </p>
            <GuestOrders saving />
            <SaveAccountButtons />
          </Card>
        )}
        <ConfirmEmail />
        {/* When they can't be read, "Saved addresses" says so: a second Home is not saved then. */}
        {!(addresses.isError && !addresses.data) && <HomeAddress addresses={addresses.data} />}
        <h2 className="text-2xl font-black">Profile</h2>
        <nav aria-label="Profile" className="divide-y divide-border rounded-2xl border border-border">
          <Link href="/orders" className="flex items-center justify-between p-4 hover:bg-surface-muted">
            <span className="font-medium">Order history</span><span className="rounded-full bg-surface-muted px-3 py-1 text-sm font-bold">View in Orders</span>
          </Link>
          <Link href="/receipts" className="flex items-center justify-between p-4 hover:bg-surface-muted">
            <span className="font-medium">My receipts</span><span aria-hidden="true">›</span>
          </Link>
          <Link href="/favourites" className="flex items-center justify-between p-4 hover:bg-surface-muted">
            <span className="font-medium">Favourites</span><span aria-hidden="true">›</span>
          </Link>
          <button type="button" onClick={() => setSheet("deals")} className="flex w-full items-center justify-between p-4 text-left hover:bg-surface-muted"><span className="font-medium">Promo codes and deals</span><span aria-hidden="true">›</span></button>
          <button type="button" onClick={() => setSheet("payments")} className="flex w-full items-center justify-between p-4 text-left hover:bg-surface-muted"><span className="font-medium">Payment methods</span><span aria-hidden="true">›</span></button>
          <Link href="/plus" className="flex items-center justify-between p-4 hover:bg-surface-muted"><span className="font-medium">Yummy Chops Plus</span><span className="rounded-full bg-primary-soft px-3 py-1 text-sm font-bold text-primary-strong">Free delivery</span></Link>
          <Link href="/rewards" className="flex items-center justify-between p-4 hover:bg-surface-muted"><span className="font-medium">Yummy points and invite friends</span><span aria-hidden="true">›</span></Link>
          <Link href="/group" className="flex items-center justify-between p-4 hover:bg-surface-muted"><span className="font-medium">Group orders</span><span aria-hidden="true">›</span></Link>
          <Link href="/help" className="flex items-center justify-between p-4 hover:bg-surface-muted"><span className="font-medium">FAQ and terms</span><span aria-hidden="true">›</span></Link>
          <Link href="/privacy" className="flex items-center justify-between p-4 hover:bg-surface-muted"><span className="font-medium">Privacy policy</span><span aria-hidden="true">›</span></Link>
          {/* A guest has nothing to sign out of: signing out would only lose the guest's orders. */}
          {!isGuest && (
            <button type="button" onClick={() => signOut()} className="w-full p-4 text-left font-medium text-danger hover:bg-surface-muted">Sign out</button>
          )}
        </nav>
        <WaysToSignIn />
        <WhatsAppConnect />
      {profile.data?.notices && <NoticeChoices chosen={profile.data.notices} />}
      <Card className="space-y-4 p-5">
        <h2 className="font-semibold">Food preferences</h2>
        {profile.isLoading ? <Skeleton className="h-28" /> : !profile.data ? (
          // Nothing to edit until what is saved has been read: saving an empty form would wipe the allergies.
          <div className="space-y-3 text-sm">
            <p role="alert">{(profile.error as Error | null)?.message ?? "We couldn't load your food preferences."}</p>
            <Button variant="outline" className="min-h-11" onClick={() => profile.refetch()} loading={profile.isFetching}>Try again</Button>
          </div>
        ) : <FoodPreferences saved={profile.data} />}
      </Card>
      {profile.data?.if_unavailable && <IfSoldOut chosen={profile.data.if_unavailable} />}
      <SavedAddresses addresses={addresses} />
      <Card className="space-y-2 p-5 text-sm">
        <h2 className="font-semibold">Your data</h2>
        <p className="text-muted">
          Under the Nigeria Data Protection Act you can get a copy of your data or delete your account.{" "}
          <Link href="/privacy" className="font-semibold text-primary">Privacy policy</Link>
        </p>
        <Button variant="outline" className="min-h-11" loading={download.isPending} onClick={() => download.mutate()}>Download my data</Button>
        <Problem error={download.error} />
      </Card>
      {!isGuest && <DeleteAccount />}
      </div>
      {sheet === "name" && <NameSheet name={name} onClose={close} onSaved={() => { close(); setRenamed(true); }} />}
      {sheet === "deals" && <DealsSheet onClose={close} />}
      {sheet === "payments" && <PaymentsSheet onClose={close} />}
    </div>
  );
}

/** Allergies and tastes. It starts from what is saved, never empty: an empty form can be saved too, and wipes the allergies. */
function FoodPreferences({ saved }: { saved: CustomerProfile }) {
  const api = useApi();
  const qc = useQueryClient();
  const [allergens, setAllergens] = useState(saved.allergens.join(", "));
  const [dietary, setDietary] = useState(saved.dietary.join(", "));
  const [personalise, setPersonalise] = useState(saved.personalisation_consent);
  // They were changed somewhere else (on the phone): that counts. Something else in the profile leaves what is typed here alone.
  useEffect(() => setAllergens(saved.allergens.join(", ")), [saved.allergens]);
  useEffect(() => setDietary(saved.dietary.join(", ")), [saved.dietary]);
  useEffect(() => setPersonalise(saved.personalisation_consent), [saved.personalisation_consent]);

  const save = useAction<CustomerProfile, Parameters<typeof api.me.updateProfile>[0]>({
    mutationFn: (food) => api.me.updateProfile(food),
    onSuccess: async () => {
      qc.removeQueries({ queryKey: ["discover-dishes"] }); // "For you" there follows these choices
      await qc.invalidateQueries({ queryKey: ["profile"] });
    },
  });
  return (
    <>
      <Field label="Allergies" htmlFor="allergens" hint="Comma separated, e.g. peanuts, shellfish. Yummy Chops' assistant never recommends these.">
        <Input id="allergens" value={allergens} onChange={(e) => setAllergens(e.target.value)} />
      </Field>
      <Field label="Dietary preferences" htmlFor="dietary" hint="e.g. vegetarian, halal">
        <Input id="dietary" value={dietary} onChange={(e) => setDietary(e.target.value)} />
      </Field>
      <Toggle checked={personalise} onChange={setPersonalise} label="Personalise recommendations using my orders and preferences" />
      <div className="flex items-center gap-3">
        <Button className="min-h-11" loading={save.isPending}
          onClick={() => save.mutate({ allergens: split(allergens), dietary: split(dietary), personalisation_consent: personalise })}>
          Save preferences
        </Button>
        {save.isSuccess && <span role="status" className="text-sm text-secondary">Saved</span>}
        {save.error && <span role="alert" className="text-sm text-danger">{save.error.message}</span>}
      </div>
    </>
  );
}

/** What happens when a shop runs out of something: the same choice as at checkout, saved as soon as it is made. */
function IfSoldOut({ chosen }: { chosen: IfUnavailable }) {
  const api = useApi();
  const qc = useQueryClient();
  const save = useMutation<CustomerProfile, Error, IfUnavailable>({
    mutationFn: (if_unavailable) => api.me.updateProfile({ if_unavailable }),
    scope: { id: "if-unavailable" }, // one after the other: the last choice is the one that stays
    onSuccess: (profile) => {
      qc.setQueryData(["profile"], profile);
      qc.removeQueries({ queryKey: ["quote"] }); // prices asked for before still say the old choice
    },
  });
  return (
    <Card className="space-y-3 p-5">
      <IfUnavailableChoice heading="h2" className="font-semibold" note="For your next orders. You can also change it when you pay."
        value={save.isPending ? save.variables : chosen} onChange={(value) => save.mutate(value)} />
      {save.isSuccess && <p role="status" className="text-sm text-secondary">Saved</p>}
      {save.error && <p role="alert" className="text-sm font-semibold text-danger">{save.error.message}</p>}
    </Card>
  );
}

/** The browser's position, asked only when the customer presses "Use my location". */
function currentPosition(): Promise<GeoPoint> {
  return new Promise((resolve, reject) => {
    if (typeof navigator === "undefined" || !navigator.geolocation) {
      reject(new Error("This browser can't share your location. Add your address at checkout instead."));
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (p) => resolve({ lat: p.coords.latitude, lng: p.coords.longitude }),
      (e) => reject(new Error(e.code === 1
        ? "Location is blocked for this site. Allow it in your browser settings, or add your address at checkout."
        : "We couldn't find your location. Try again.")),
      { enableHighAccuracy: true, timeout: 15_000, maximumAge: 60_000 },
    );
  });
}

/** Asks for the number the rider calls when the saved address has none: checkout, group orders and Yummy use it. */
function RiderNumber({ address }: { address: SavedAddress }) {
  const api = useApi();
  const qc = useQueryClient();
  const { user } = useAuth();
  const [phone, setPhone] = useState(() => rememberedPhone(user?.uid) ?? "");
  const contact = normaliseNigerianPhone(phone);
  const save = useAction({
    mutationFn: async () => {
      if (!contact) throw new Error(INVALID_PHONE);
      const { id, ...rest } = address;
      await api.me.updateAddress(id, { ...rest, contact_phone: contact });
      rememberPhone(contact, user?.uid);
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["addresses"] }),
  });
  return (
    <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
      <Field label="Phone number for the rider" htmlFor="home-phone">
        <Input id="home-phone" value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="0803 000 0000" inputMode="tel" autoComplete="tel" maxLength={20} />
      </Field>
      <Button type="submit" variant="outline" className="min-h-11" loading={save.isPending} disabled={!phone.trim()}>Save number</Button>
      {save.error && <p role="alert" className="w-full text-sm text-danger">{save.error.message}</p>}
    </form>
  );
}

/**
 * Home address by GPS (ADR-0032): the browser's position, looked up, shown on the map and saved as "Home". Where only the
 * neighbourhood is known, they add the street and the number first. Changing it is changing a saved address like any other,
 * which can also be moved to where the customer is.
 */
function HomeAddress({ addresses }: { addresses: SavedAddress[] | undefined }) {
  const api = useApi();
  const qc = useQueryClient();
  const { user } = useAuth();
  const { areas, deliverTo } = useLocation();
  const home = addresses?.find(isHome);
  const [changing, setChanging] = useState(false);
  /** Where they are, when that has no street yet. */
  const [rough, setRough] = useState<{ found: PlaceLookup; point: GeoPoint } | null>(null);
  const [street, setStreet] = useState("");
  const [noStreet, setNoStreet] = useState(false);

  const add = ({ found: { place }, point, line1 }: { found: PlaceLookup; point: GeoPoint; line1: string }) => {
    const city = place.city === "enugu" ? CITY_NAMES.enugu : CITY_NAMES.lagos;
    return api.me.addAddress({
      label: "Home", line1, area: place.area ?? nearestArea(point, areas)?.name ?? null,
      city, state: city, location: point, place_id: place.place_id, contact_phone: normaliseNigerianPhone(rememberedPhone(user?.uid)),
    });
  };
  const added = async (saved: SavedAddress | null) => {
    if (!saved) return;
    deliverTo(saved);
    await qc.invalidateQueries({ queryKey: ["addresses"] });
  };
  const locate = useAction<SavedAddress | null>({
    mutationFn: async () => {
      const point = await currentPosition();
      const found = await api.places.reverse(point);
      if (!found.serviceable) throw new Error(`Yummy Chops doesn't deliver to ${found.place.formatted_address} yet.`);
      if (isPrecise(found)) return add({ found, point, line1: found.place.formatted_address });
      setRough({ found, point });
      return null;
    },
    onSuccess: added,
  });
  const save = useAction<SavedAddress, Parameters<typeof add>[0]>({
    mutationFn: add,
    onSuccess: async (saved) => {
      await added(saved);
      setRough(null);
      setStreet("");
    },
  });

  return (
    <Card className="space-y-3 p-5">
      <h2 className="font-semibold">Home address</h2>
      {!addresses ? <Skeleton className="h-16" /> : home ? (
        <>
          <MapView height={180} pins={[{ point: home.location, kind: "home", label: "Home" }]} googleKey={GOOGLE_MAPS_BROWSER_KEY} />
          <div className="flex items-center justify-between gap-3">
            <AddressText address={home} />
            <Button variant="outline" className="min-h-11 shrink-0" onClick={() => setChanging(true)}>Change</Button>
          </div>
          {!home.contact_phone && <RiderNumber address={home} />}
          {changing && <AddressSheet address={home} onClose={() => setChanging(false)} />}
        </>
      ) : rough ? (
        <form className="space-y-3" noValidate onSubmit={(e) => {
          e.preventDefault();
          if (street.trim().length < 3) setNoStreet(true); // the shortest that the server takes
          else save.mutate({ ...rough, line1: street.trim() });
        }}>
          <MapView height={180} pins={[{ point: rough.point, kind: "home", label: "Home" }]} googleKey={GOOGLE_MAPS_BROWSER_KEY} />
          <p role="status" className="text-sm">We found where you are, but not the street: {rough.found.place.formatted_address}.</p>
          <Field label="Street and house number" htmlFor="home-street" error={noStreet ? "Add your street and house number so the rider can find you" : undefined}>
            <Input id="home-street" value={street} maxLength={200} autoComplete="street-address" autoFocus aria-invalid={noStreet}
              onChange={(e) => { setStreet(e.target.value); setNoStreet(false); }} />
          </Field>
          <Problem error={save.error} />
          <div className="flex flex-wrap gap-2">
            <Button type="submit" className="min-h-11" loading={save.isPending}>Save as Home</Button>
            <Button variant="outline" className="min-h-11" onClick={() => { save.reset(); setRough(null); }}>Not now</Button>
          </div>
        </form>
      ) : (
        <>
          <p className="text-sm text-muted">Save where you live so checkout fills it in. We ask your browser for your location only when you press the button.</p>
          <Button className="min-h-11" onClick={() => locate.mutate()} loading={locate.isPending}>Use my location</Button>
          {locate.error && <p role="alert" className="text-sm text-danger">{locate.error.message}</p>}
        </>
      )}
    </Card>
  );
}
