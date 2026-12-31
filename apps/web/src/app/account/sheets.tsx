"use client";

import { formatDateTime, formatNaira, type CustomerProfile, type RewardVoucher } from "@gudmeal/api-client";
import { Button, ErrorState, Field, Input, Skeleton } from "@gudmeal/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Gift, Lock, Undo2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { CopyButton } from "@/components/copy-button";
import { OfferLine } from "@/components/offer";
import { Problem } from "@/components/order-parts";
import { Sheet } from "@/components/sheet";
import { publicApi, useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useLocation } from "@/lib/location";
import { useAction } from "@/lib/order-actions";

/** What can be taken off an order: their own vouchers first, then what the shops near them offer, each with its code. */
export function DealsSheet({ onClose }: { onClose: () => void }) {
  const api = useApi();
  const { near, area } = useLocation();
  const vouchers = useQuery({ queryKey: ["my-vouchers"], queryFn: () => api.rewards.vouchers() });
  const shops = useQuery({
    queryKey: ["deals", area.city, near.lat, near.lng],
    queryFn: () => publicApi.catalog.restaurants({ ...near, city: area.city, vertical: "all", category: "promotions", limit: 100 }),
  });
  const offers = shops.data?.flatMap((shop) => (shop.promotions ?? []).map((offer) => ({ shop, offer })));
  return (
    <Sheet open onClose={onClose} title="Promo codes and deals">
      <div className="space-y-5 text-sm">
        <p>Enter the code at checkout.</p>
        {vouchers.error ? (
          <ErrorState title="We couldn't read your vouchers" message={vouchers.error.message} onRetry={() => void vouchers.refetch()} />
        ) : vouchers.data && vouchers.data.length > 0 && (
          <section className="space-y-2">
            <h3 className="text-base font-extrabold">Your vouchers</h3>
            <ul aria-label="Your vouchers" className="space-y-2">{vouchers.data.map((v) => <Voucher key={v.code} voucher={v} />)}</ul>
          </section>
        )}
        <section className="space-y-2">
          <h3 className="text-base font-extrabold">Deals near you</h3>
          {offers?.length ? (
            <ul aria-label="Deals near you" className="space-y-2">
              {offers.map(({ shop, offer }) => <li key={`${shop.id} ${offer.code}`}><OfferLine shop={shop} offer={offer} /></li>)}
            </ul>
          ) : offers ? (
            <p className="text-muted">No deals in your area right now.</p>
          ) : shops.error ? (
            <ErrorState title="We couldn't read the deals" message={shops.error.message} onRetry={() => void shops.refetch()} />
          ) : <Skeleton className="h-24" />}
        </section>
      </div>
    </Sheet>
  );
}

function Voucher({ voucher: v }: { voucher: RewardVoucher }) {
  return (
    <li className="flex flex-wrap items-center gap-3 rounded-lg bg-secondary-soft p-3">
      <Gift className="size-5 shrink-0 text-secondary" aria-hidden="true" />
      <div className="min-w-0 flex-1 basis-40">
        <p className="font-bold">{formatNaira(v.value_kobo)} off</p>
        <p className="break-words">
          {[v.description, v.min_subtotal_kobo > 0 && `orders from ${formatNaira(v.min_subtotal_kobo)}`, v.ends_at && `until ${formatDateTime(v.ends_at)}`]
            .filter(Boolean).join(" · ")}
        </p>
        <p className="break-words">Code: <strong>{v.code}</strong></p>
      </div>
      <CopyButton text={v.code} label="Copy code" />
    </li>
  );
}

/** How one can pay, and how money comes back, in the app's words. */
export function PaymentsSheet({ onClose }: { onClose: () => void }) {
  return (
    <Sheet open onClose={onClose} title="Payments">
      <ul className="space-y-5 pb-4 text-sm">
        <li className="flex items-start gap-4">
          <Lock className="size-6 shrink-0" aria-hidden="true" />
          <div>
            <p className="font-bold">Card, bank transfer or USSD</p>
            <p className="text-muted">Paid on a secure payment page. Yummy Chops never stores your card.</p>
          </div>
        </li>
        <li className="flex items-start gap-4">
          <Undo2 className="size-6 shrink-0" aria-hidden="true" />
          <div>
            <p className="font-bold">Refunds</p>
            <p className="text-muted">They go back the way you paid.</p>
            <Link href="/refunds" className="inline-flex min-h-11 items-center font-semibold text-primary underline">How refunds work</Link>
          </div>
        </li>
      </ul>
    </Sheet>
  );
}

/**
 * Two places keep a name. Our team finds people by the one in the profile, and the server looks at it; shops, riders and the
 * friends in a group order read the one that belongs to the sign-in.
 */
export function NameSheet({ name, onClose, onSaved }: { name: string; onClose: () => void; onSaved: () => void }) {
  const api = useApi();
  const qc = useQueryClient();
  const { rename } = useAuth();
  const [text, setText] = useState(name);
  const [missing, setMissing] = useState(false);
  const save = useAction<void, string>({
    mutationFn: async (next) => {
      const profile = await api.me.updateProfile({ display_name: next });
      qc.setQueryData<CustomerProfile>(["profile"], profile);
      await rename(next).catch(() => {
        throw new Error("Shops and riders can't read your new name yet. Press “Save” again.");
      });
    },
    onSuccess: onSaved,
  });

  function submit() {
    const next = text.trim().replace(/\s+/g, " ");
    if (next) save.mutate(next);
    else setMissing(true);
  }

  return (
    <Sheet open onClose={onClose} title={name ? "Change your name" : "Add your name"}>
      <form className="space-y-4 pb-2" noValidate onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <Field label="Your name" htmlFor="profile-name" hint="Shops, riders and the friends in a group order see it." error={missing ? "Enter your name" : undefined}>
          <Input id="profile-name" value={text} maxLength={60} autoComplete="name" aria-invalid={missing} onChange={(e) => { setText(e.target.value); setMissing(false); }} />
        </Field>
        <Problem error={save.error} />
        <Button type="submit" block size="lg" loading={save.isPending}>Save</Button>
      </form>
    </Sheet>
  );
}
