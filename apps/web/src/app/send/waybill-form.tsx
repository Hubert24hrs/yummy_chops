"use client";

import {
  ApiError,
  formatNaira,
  idempotentCalls,
  type ParcelCategory,
  type ParcelSize,
  type PlaceArea,
  type WaybillHub,
  type WaybillParty,
  type WaybillQuote,
} from "@gudmeal/api-client";
import { Button, Field, Input, Select, cn } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { Building2, Home, Package, Truck } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { BookingProblem } from "@/components/pay-problem";
import { HowToPay } from "@/components/payment-page";
import { publicApi, useApi } from "@/lib/api";
import { INTERSTATE_COMING_SOON, useInterstateOpen } from "@/lib/waybills";
import { useAuth } from "@/lib/auth";
import { INVALID_PHONE, normaliseNigerianPhone } from "@/lib/contact-phone";
import { AREAS, kmBetween, useLocation } from "@/lib/location";
import { usePayForBooking } from "./pay-for-booking";

const SIZES: { id: ParcelSize; label: string; hint: string }[] = [
  { id: "small", label: "Small", hint: "Documents, phone, shoes · up to 5 kg" },
  { id: "medium", label: "Medium", hint: "Shoebox to small carton · up to 10 kg" },
  { id: "large", label: "Large", hint: "Bulky but fits a bike · up to 20 kg" },
];
const CATEGORIES: Record<ParcelCategory, string> = {
  documents: "Documents", clothing: "Clothing", electronics: "Electronics", food: "Food",
  cosmetics: "Cosmetics", household: "Household", other: "Other",
};

interface Person { name: string; phone: string; area: string; line1: string; notes: string }
const BLANK: Person = { name: "", phone: "", area: "", line1: "", notes: "" };
type Who = "Sender" | "Recipient";

function Choice({ checked, onClick, icon: Icon, title, note, disabled = false }: {
  checked: boolean; onClick: () => void; icon: typeof Home; title: string; note: ReactNode; disabled?: boolean;
}) {
  return (
    <button type="button" role="radio" aria-checked={checked} disabled={disabled} onClick={onClick}
      className={cn("flex w-full items-center gap-3 rounded-2xl border-2 p-3 text-left",
        checked ? "border-primary bg-primary-soft" : "border-border", disabled && "cursor-not-allowed opacity-50")}>
      <Icon className="size-5 shrink-0 text-primary" aria-hidden="true" />
      <span className="min-w-0 break-words"><span className="block font-bold">{title}</span><span className="text-sm text-muted">{note}</span></span>
    </button>
  );
}

/** Where the package is brought to or collected at. What shows as chosen is what is sent: the server knows of no "nearest" hub. */
function Hubs({ title, hubs, chosen, onChoose }: { title: string; hubs: WaybillHub[]; chosen?: WaybillHub; onChoose: (id: string) => void }) {
  if (!hubs.length) return null;
  return (
    <div className="space-y-1.5">
      <p className="text-sm font-semibold" aria-hidden="true">{title}</p>
      <div className="grid gap-2" role="radiogroup" aria-label={title}>
        {hubs.map((h) => (
          <Choice key={h.id} checked={h === chosen} onClick={() => onChoose(h.id)} icon={Building2} title={h.name}
            note={<>{h.address}{h.hours && <span className="block">Open {h.hours}</span>}</>} />
        ))}
      </div>
    </div>
  );
}

export function WaybillForm() {
  const api = useApi();
  const { user } = useAuth();
  const { area, near } = useLocation();
  const origins = useQuery({ queryKey: ["waybill-origins"], queryFn: () => publicApi.waybills.origins(), staleTime: 300_000 });
  const areas = useQuery({ queryKey: ["areas"], queryFn: () => publicApi.catalog.areas() });
  const areaList: PlaceArea[] = areas.data ?? AREAS.map((a) => ({ name: a.name, city: a.city, lat: a.location.lat, lng: a.location.lng }));
  const [chosenOrigin, setOrigin] = useState("lagos");
  // The first open city when nothing can be sent from the chosen one: a list of one city could never be changed to it.
  const origin = !origins.data?.length || origins.data.some((o) => o.id === chosenOrigin) ? chosenOrigin : origins.data[0]!.id;
  const routes = useQuery({
    queryKey: ["waybill-destinations", origin], queryFn: () => publicApi.waybills.destinations(origin), staleTime: 300_000,
  });
  const [destination, setDestination] = useState("");
  const [firstMile, setFirstMile] = useState<"pickup" | "dropoff">("pickup");
  const [originHub, setOriginHub] = useState("");
  const [lastMile, setLastMile] = useState<"door" | "collect">("door");
  const [destHub, setDestHub] = useState("");
  const [sender, setSender] = useState<Person>(BLANK);
  const [recipient, setRecipient] = useState<Person>(BLANK);
  const [size, setSize] = useState<ParcelSize>("small");
  const [weight, setWeight] = useState("1");
  const [category, setCategory] = useState<ParcelCategory>("clothing");
  const [what, setWhat] = useState("");
  const [quote, setQuote] = useState<WaybillQuote | null>(null);
  const [error, setError] = useState<ApiError | string | null>(null);
  /** Whose phone number can't be one: it is said at the field. */
  const [wrongPhone, setWrongPhone] = useState<Who | null>(null);
  const [busy, setBusy] = useState(false);
  const [sendBooking] = useState(() => idempotentCalls("waybill"));
  const payForBooking = usePayForBooking();

  useEffect(() => {
    setSender((s) => ({ ...s, name: s.name || user?.displayName || "", phone: s.phone || user?.phoneNumber || "" }));
  }, [user]);

  const originInfo = origins.data?.find((o) => o.id === origin);
  const dest = routes.data?.destinations.find((d) => d.city === destination);
  const canPickup = originInfo?.home_pickup ?? true;
  const canDoor = dest?.door_delivery ?? true;
  const canCollect = !dest || dest.collection_hubs.length > 0;
  const pickup = firstMile === "pickup" && canPickup;
  const door = (lastMile === "door" && canDoor) || !canCollect;
  /** The nearest to the customer first, when they are in the city of these hubs. The first one counts until another is chosen. */
  const nearestFirst = (hubs: WaybillHub[] = []) =>
    hubs.every((h) => h.city === area.city) ? [...hubs].sort((a, b) => kmBetween(near, a.location) - kmBetween(near, b.location)) : hubs;
  const dropoffHubs = nearestFirst(routes.data?.dropoff_hubs);
  const collectionHubs = nearestFirst(dest?.collection_hubs);
  const dropAt = dropoffHubs.find((h) => h.id === originHub) ?? dropoffHubs[0];
  const collectAt = collectionHubs.find((h) => h.id === destHub) ?? collectionHubs[0];
  const interstateOpen = useInterstateOpen();
  /** How often something changed that the price depends on: a price that was asked for before that is not shown. */
  const changes = useRef(0);
  const changed = () => {
    changes.current += 1;
    setQuote(null);
  };
  const find = (name: string, city: string) => areaList.find((a) => a.name === name && a.city === city);

  function party(p: Person, city: string, withAddress: boolean): WaybillParty {
    const base = { name: p.name.trim(), phone: normaliseNigerianPhone(p.phone)! };
    if (!withAddress) return base;
    const a = find(p.area, city)!;
    return { ...base, line1: p.line1.trim(), area: a.name, location: { lat: a.lat, lng: a.lng }, instructions: p.notes.trim() || null };
  }

  /** What is missing first, in words, or whose phone number can't be one. */
  function validate(): string | { phone: Who } | null {
    if (!dest) return "Choose where the package is going";
    const people = [["Sender", sender, pickup, origin, "pickup"], ["Recipient", recipient, door, destination, "delivery"]] as const;
    for (const [who, p, withAddress, city, place] of people) {
      if (p.name.trim().length < 2) return `Enter the ${who.toLowerCase()}’s name`;
      if (!normaliseNigerianPhone(p.phone)) return { phone: who };
      if (withAddress && !find(p.area, city)) return `Choose the ${place} area`;
      if (withAddress && p.line1.trim().length < 3) return `Enter the ${place} street address`;
    }
    if (!(Number(weight) > 0)) return "Enter the weight in kg";
    return null;
  }

  async function getPrice() {
    const problem = validate();
    if (typeof problem === "string") return setError(problem);
    if (problem) {
      setError(null);
      setWrongPhone(problem.phone);
      document.getElementById(`wb-${problem.phone}-phone`)?.focus(); // it can be far above the button
      return;
    }
    setBusy(true);
    setError(null);
    // The price is for these: they stay chosen, also when they choose another area on the site and the list is sorted anew.
    if (dropAt) setOriginHub(dropAt.id);
    if (collectAt) setDestHub(collectAt.id);
    const asked = changes.current;
    try {
      const price = await api.waybills.quote({
        origin_city: origin, destination_city: destination,
        first_mile: pickup ? "pickup" : "dropoff", last_mile: door ? "door" : "collect",
        origin_hub_id: pickup ? null : dropAt?.id ?? null,
        destination_hub_id: door ? null : collectAt?.id ?? null,
        sender: party(sender, origin, pickup), recipient: party(recipient, destination, door),
        size, weight_kg: Number(weight), category, description: what.trim(),
      });
      if (asked === changes.current) setQuote(price); // else it would be booked as it was then
    } catch (e) {
      setError(e instanceof ApiError ? e : "Couldn’t get a price. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  async function book() {
    if (!quote) return;
    setBusy(true);
    setError(null);
    try {
      // A new price is a new request with a new key, and so is trying again after a refusal; only a request the API
      // may not have answered keeps its key. Booking one quote twice gives the same order.
      const order = await sendBooking({ quote: quote.id }, (key) => api.waybills.book(quote.id, key));
      await payForBooking(order.id);
    } catch (e) {
      setError(e instanceof ApiError ? e : "Couldn’t book the waybill. Please try again.");
      // The price is no longer held: the button goes back to asking for a new one.
      if (e instanceof ApiError && (e.code === "quote_expired" || e.code === "price_changed")) setQuote(null);
      setBusy(false);
    }
  }

  const personFields = (p: Person, set: (v: Person) => void, who: Who, city: string, withAddress: boolean) => (
    <div className="grid gap-3 sm:grid-cols-2">
      <Field label={`${who} name`} htmlFor={`wb-${who}-name`}>
        <Input id={`wb-${who}-name`} value={p.name} onChange={(e) => { set({ ...p, name: e.target.value }); changed(); }} />
      </Field>
      <Field label={`${who} phone`} htmlFor={`wb-${who}-phone`} error={wrongPhone === who ? INVALID_PHONE : undefined}>
        <Input id={`wb-${who}-phone`} inputMode="tel" value={p.phone} aria-invalid={wrongPhone === who}
          onChange={(e) => { set({ ...p, phone: e.target.value }); setWrongPhone(null); changed(); }} />
      </Field>
      {withAddress && (
        <>
          <Field label="Area" htmlFor={`wb-${who}-area`}>
            <Select id={`wb-${who}-area`} value={p.area} onChange={(e) => { set({ ...p, area: e.target.value }); changed(); }}>
              <option value="">Choose area</option>
              {areaList.filter((a) => a.city === city).map((a) => <option key={a.name} value={a.name}>{a.name}</option>)}
            </Select>
          </Field>
          <Field label="Street address and landmark" htmlFor={`wb-${who}-line`}>
            <Input id={`wb-${who}-line`} value={p.line1} onChange={(e) => { set({ ...p, line1: e.target.value }); changed(); }} />
          </Field>
        </>
      )}
    </div>
  );

  if (interstateOpen === false) {
    // No route can be booked yet (the API would refuse every quote): say so instead of a form that cannot work.
    return (
      <div role="status" className="space-y-3 rounded-2xl border border-border bg-surface p-6 text-center">
        <p className="text-lg font-extrabold">Coming soon</p>
        <p className="text-muted">{INTERSTATE_COMING_SOON} Within Lagos or Enugu, you can send a package today.</p>
        <Link href="/send" className="inline-flex min-h-11 items-center rounded-full bg-primary px-4 text-sm font-bold text-on-primary">
          Send within the city
        </Link>
      </div>
    );
  }

  const b = quote?.breakdown;
  return (
    <div className="space-y-6">
      <section className="space-y-3">
        <h2 className="flex items-center gap-2 text-lg font-extrabold"><Truck className="size-5 text-primary" aria-hidden="true" /> Route</h2>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="From" htmlFor="wb-from">
            <Select id="wb-from" value={origin} onChange={(e) => { setOrigin(e.target.value); setDestination(""); setOriginHub(""); changed(); }}>
              {(origins.data ?? [{ id: "lagos", name: "Lagos" }, { id: "enugu", name: "Enugu" }]).map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
            </Select>
          </Field>
          <Field label="To" htmlFor="wb-to">
            <Select id="wb-to" value={destination} onChange={(e) => { setDestination(e.target.value); setDestHub(""); changed(); }}>
              <option value="">Choose city</option>
              {routes.data?.destinations.map((d) => (
                <option key={d.city} value={d.city}>
                  {d.name}: from {formatNaira(d.from_kobo)}, {d.transit_days[0] === d.transit_days[1] ? `${d.transit_days[0]} day` : `${d.transit_days[0]}–${d.transit_days[1]} days`}
                </option>
              ))}
            </Select>
          </Field>
        </div>
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-extrabold">How does it start?</h2>
        <div className="grid gap-2 sm:grid-cols-2" role="radiogroup" aria-label="First mile">
          <Choice checked={pickup} disabled={!canPickup} onClick={() => { setFirstMile("pickup"); changed(); }} icon={Home}
            title="A rider picks it up" note={canPickup ? "From your address, taken to our hub" : "Not available in this city"} />
          <Choice checked={!pickup} onClick={() => { setFirstMile("dropoff"); changed(); }} icon={Building2}
            title="I’ll drop it at a hub" note="No pickup fee" />
        </div>
        {!pickup && <Hubs title="Drop-off hub" hubs={dropoffHubs} chosen={dropAt} onChoose={(id) => { setOriginHub(id); changed(); }} />}
        {personFields(sender, setSender, "Sender", origin, pickup)}
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-extrabold">How does it end?</h2>
        <div className="grid gap-2 sm:grid-cols-2" role="radiogroup" aria-label="Last mile">
          <Choice checked={door} disabled={!canDoor} onClick={() => { setLastMile("door"); changed(); }} icon={Home}
            title="Door delivery" note={canDoor ? "A rider delivers to the recipient" : "Not available in this city yet"} />
          <Choice checked={!door} disabled={!canCollect} onClick={() => { setLastMile("collect"); changed(); }} icon={Building2}
            title="Collect at a hub" note={canCollect ? "The recipient shows a collection code" : "Not available in this city yet"} />
        </div>
        {!door && <Hubs title="Collection point" hubs={collectionHubs} chosen={collectAt} onChoose={(id) => { setDestHub(id); changed(); }} />}
        {!door && !dest && <p className="text-sm text-muted">Choose where it is going first, then the hubs there show here.</p>}
        {personFields(recipient, setRecipient, "Recipient", destination, door)}
      </section>

      <section className="space-y-3">
        <h2 className="flex items-center gap-2 text-lg font-extrabold"><Package className="size-5 text-primary" aria-hidden="true" /> The package</h2>
        <div className="grid gap-2 sm:grid-cols-3" role="radiogroup" aria-label="Package size">
          {SIZES.map((s) => (
            <button key={s.id} type="button" role="radio" aria-checked={size === s.id} onClick={() => { setSize(s.id); changed(); }}
              className={`rounded-2xl border-2 p-3 text-left ${size === s.id ? "border-primary bg-primary-soft" : "border-border"}`}>
              <span className="block font-bold">{s.label}</span>
              <span className="text-sm text-muted">{s.hint}</span>
            </button>
          ))}
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Weight (kg)" htmlFor="wb-weight">
            <Input id="wb-weight" inputMode="decimal" value={weight} onChange={(e) => { setWeight(e.target.value); changed(); }} />
          </Field>
          <Field label="What is it? (optional)" htmlFor="wb-what">
            <Input id="wb-what" maxLength={200} value={what} onChange={(e) => { setWhat(e.target.value); changed(); }} />
          </Field>
        </div>
        <div className="flex flex-wrap gap-2">
          {(Object.keys(CATEGORIES) as ParcelCategory[]).map((c) => (
            <button key={c} type="button" aria-pressed={category === c} onClick={() => { setCategory(c); changed(); }}
              className={`min-h-11 rounded-full border px-4 py-1.5 text-sm font-semibold ${category === c ? "border-primary bg-primary-soft" : "border-border"}`}>
              {CATEGORIES[c]}
            </button>
          ))}
        </div>
      </section>

      {quote && b && (
        <div className="rounded-2xl border border-border bg-surface p-4" aria-live="polite">
          <Row label={`${quote.details.origin_city_name} → ${quote.details.destination_city_name} (${quote.details.weight_kg} kg)`} value={b.linehaul_fee_kobo ?? 0} />
          {(b.pickup_fee_kobo ?? 0) > 0 && <Row label="Rider pickup" value={b.pickup_fee_kobo!} />}
          {b.delivery_fee_kobo > 0 && <Row label="Door delivery" value={b.delivery_fee_kobo} />}
          <Row label="Booking fee" value={b.service_fee_kobo} />
          <Row label="VAT on fees" value={b.vat_kobo} />
          <div className="my-2 border-t border-border" />
          <Row label="Total" value={b.total_kobo} bold />
          <p className="mt-2 text-sm">Expected <strong>{quote.eta_text}</strong></p>
          <p className="mt-1 text-xs text-muted">
            {quote.details.first_mile === "dropoff" ? `Drop it at ${quote.details.origin_hub_name}. ` : ""}
            {quote.details.last_mile === "collect" ? `Collect at ${quote.details.destination_hub_name}. ` : ""}
            Carried by {quote.details.carrier_name}.
          </p>
        </div>
      )}
      {quote && <HowToPay className="px-4 text-sm font-semibold" />}

      <div className="fixed inset-x-0 bottom-[64px] z-20 border-t border-border bg-background/95 p-3 backdrop-blur md:static md:border-0 md:bg-transparent md:p-0">
        {error && <BookingProblem error={error} />}
        <Button size="lg" block loading={busy} onClick={quote ? book : getPrice}>
          {quote ? `Book & pay ${formatNaira(quote.breakdown.total_kobo)}` : "See price"}
        </Button>
      </div>
    </div>
  );
}

function Row({ label, value, bold = false }: { label: string; value: number; bold?: boolean }) {
  return (
    <p className={`flex justify-between gap-3 py-0.5 ${bold ? "text-lg font-extrabold" : ""}`}>
      <span>{label}</span>
      <span className="shrink-0">{formatNaira(value)}</span>
    </p>
  );
}
