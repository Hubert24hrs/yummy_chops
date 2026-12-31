"use client";

import {
  ApiError, formatNaira, formatTime, idempotentCalls, type CartLine, type GroupOrder, type IfUnavailable, type SplitMode,
} from "@gudmeal/api-client";
import { Badge, Button, Card, ErrorState, Field, Input, Price, Skeleton, Toggle, cn } from "@gudmeal/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Lock, LockOpen, Plus, Users } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { CodeChip, GroupBill, GroupItems, groupIsUnpaid, groupStatusLabel, groupStatusTone, ShareButton } from "@/components/growth";
import { IfUnavailableChoice } from "@/components/if-unavailable";
import { ItemDialog } from "@/components/item-dialog";
import { ArrivalTime, LONG_LABEL, Problem, StaleNote } from "@/components/order-parts";
import { PayProblem } from "@/components/pay-problem";
import { goToPaymentPage, HowToPay } from "@/components/payment-page";
import { RefundCards } from "@/components/refund-cards";
import { Sheet } from "@/components/sheet";
import { useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { allergiesSaid } from "@/lib/cart";
import { normaliseNigerianPhone, phoneProblem, rememberedPhone, rememberPhone } from "@/lib/contact-phone";
import { useAction } from "@/lib/order-actions";
import { arrival, isInProgress, type Timed } from "@/lib/orders";

const errorText = (e: unknown) => (e instanceof ApiError ? e.message : "Something went wrong. Please try again.");

function myCartLines(g: GroupOrder, exceptLineId?: string): CartLine[] {
  const me = g.members.find((m) => m.me);
  return g.lines
    .filter((l) => l.member_uid === me?.uid && l.id !== exceptLineId)
    .map((l) => ({ item_id: l.item_id, quantity: l.quantity, selections: l.selections, notes: l.notes }));
}

/** Nothing happens to it any more, so nobody needs to ask again and again. When its order was cancelled the group itself is
 * closed a moment later, and only then it says why. */
const isOver = (g: GroupOrder) => g.status === "cancelled" || g.status === "expired"
  || (!!g.order && g.order.status !== "cancelled" && !isInProgress(g.order));

export function GroupView({ id }: { id: string }) {
  const api = useApi();
  const qc = useQueryClient();
  const router = useRouter();
  const { user } = useAuth();
  const group = useQuery({
    queryKey: ["group", id], queryFn: () => api.groups.get(id), networkMode: "always", refetchOnReconnect: true,
    refetchInterval: ({ state }) => (state.data && isOver(state.data) ? false : 5000),
  });
  const g = group.data;
  const menu = useQuery({
    queryKey: ["restaurant", g?.restaurant.id],
    enabled: Boolean(g && g.status === "open"),
    queryFn: () => api.catalog.restaurant(g!.restaurant.id),
    // Things sell out while friends choose: read again every two minutes and when somebody comes back to the page.
    staleTime: 60_000, networkMode: "always", refetchInterval: 120_000, refetchOnWindowFocus: true,
  });
  const beforeOrder = g?.status === "open" || g?.status === "locked";
  // What the host chose the last time. It is only sent when they choose something else here.
  const profile = useQuery({ queryKey: ["profile"], queryFn: () => api.me.profile(), enabled: Boolean(g?.is_host && beforeOrder) });
  const [ifSoldOut, setIfSoldOut] = useState<IfUnavailable | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const chosen = menu.data?.sections.flatMap((s) => s.items).find((i) => i.id === selected); // as the menu has it now
  /** What this person typed here about their allergies; until then what they said with an item of theirs. */
  const [allergies, setAllergies] = useState<string | null>(null);
  const [voucher, setVoucher] = useState("");
  /** For a group that collects its order: a delivery has its number with the address. As typed; until then the one we know. */
  const [phone, setPhone] = useState<string | null>(null);
  const number = phone ?? rememberedPhone(user?.uid) ?? user?.phoneNumber ?? "";
  const contact = g?.fulfillment === "pickup" ? normaliseNigerianPhone(number) : null;
  // One sender for each kind of payment. A request keeps its key only until the API answers it: another voucher, or
  // trying again after a refusal, is a new request (see `idempotentCalls`).
  const [send] = useState(() => ({
    checkout: idempotentCalls("group"), share: idempotentCalls("share"), rest: idempotentCalls("rest"), order: idempotentCalls("checkout"),
  }));
  // A read that was on its way already does not know of the change yet, and the next one would go out without it.
  const set = async (next: GroupOrder) => {
    await qc.cancelQueries({ queryKey: ["group", id] });
    qc.setQueryData(["group", id], next);
  };

  const lines = useAction({ mutationFn: (next: CartLine[]) => api.groups.setLines(id, next), onSuccess: set });
  const ready = useAction({ mutationFn: (v: boolean) => api.groups.setReady(id, v), onSuccess: set });
  const lock = useAction({ mutationFn: (v: boolean) => (v ? api.groups.lock(id) : api.groups.unlock(id)), onSuccess: set });
  const split = useAction({ mutationFn: (mode: SplitMode) => api.groups.setSplitMode(id, mode), onSuccess: set });
  const place = useAction({
    mutationFn: () => {
      const body = { voucher_code: voucher.trim() || undefined, if_unavailable: ifSoldOut ?? undefined, contact_phone: contact ?? undefined };
      return send.checkout(body, (key) => api.groups.checkout(id, key, body));
    },
    onSuccess: (next) => {
      void set(next);
      void qc.invalidateQueries({ queryKey: ["profile"] }); // the choice is remembered there
      if (contact) rememberPhone(contact, user?.uid);
    },
  });
  const pay = useAction({
    mutationFn: (rest: boolean) => {
      const body = { cover_rest: rest };
      return (rest ? send.rest : send.share)(body, (key) => api.groups.pay(id, key, body));
    },
    onSuccess: (res) => goToPaymentPage(res.payment),
  });
  const hostPays = useAction({
    mutationFn: () => {
      const order = g!.order!.id;
      return send.order({ order }, (key) => api.orders.checkout(order, key));
    },
    onSuccess: goToPaymentPage,
  });
  /** What they are asked about: neither can be taken back. */
  const [asking, setAsking] = useState<"cancel" | "leave" | null>(null);
  const cancel = useAction({
    mutationFn: () => api.groups.cancel(id),
    onSuccess: (next) => {
      setAsking(null);
      return set(next);
    },
  });
  const leave = useAction({
    mutationFn: () => api.groups.removeMember(id, g!.members.find((m) => m.me)!.uid),
    onSuccess: () => {
      setAsking(null);
      void qc.invalidateQueries({ queryKey: ["groups"] }); // it is not one of theirs any more
      router.push("/group");
    },
  });
  // Placing the order makes the page much shorter: without this the host looks at the end of it, far below the bill.
  const bill = useRef<HTMLDivElement>(null);
  const placed = place.isSuccess && g?.status === "ordered";
  useEffect(() => {
    if (placed) bill.current?.scrollIntoView?.({ block: "start" });
  }, [placed]);

  if (group.isLoading) return <div className="container-page max-w-3xl py-8"><Skeleton className="h-96" /></div>;
  const missing = group.error instanceof ApiError && group.error.status === 404;
  if (!g || missing) {
    return (
      <div className="container-page max-w-3xl py-8">
        <ErrorState message={missing ? "This group order isn't available. Ask the host for the code and join from the Group orders page." : errorText(group.error)}
          onRetry={missing ? undefined : () => group.refetch()} />
      </div>
    );
  }

  const me = g.members.find((m) => m.me);
  const lastTime = profile.data?.if_unavailable;
  const iPaid = g.shares.some((s) => s.me && s.status === "paid" && !s.paid_by_host);
  const error = [lines, ready, lock, split, place, pay, hostPays].map((m) => m.error).find(Boolean);
  const origin = typeof window === "undefined" ? "" : window.location.origin;
  const timed: Timed | null = g.order?.progress
    ? { progress: g.order.progress, fulfillment: g.fulfillment, estimated_delivery_at: g.order.estimated_delivery_at ?? null } : null;

  return (
    <div className="container-page max-w-3xl space-y-5 py-8 pb-28 md:pb-12">
      {group.error && <StaleNote error={group.error} since={group.dataUpdatedAt} onRetry={() => group.refetch()} />}
      <Card className="space-y-3 p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="flex items-center gap-2 text-sm font-semibold text-muted">
              <Users className="size-4" aria-hidden="true" /> Group order · {g.is_host ? "you're the host" : `hosted by ${g.host_name}`}
            </p>
            <h1 className="font-display text-3xl">{g.restaurant.name}</h1>
            <p className="text-sm text-muted">
              {g.fulfillment === "delivery" ? `Delivery to ${g.delivery_area ?? "the host's address"}` : "Pickup"} ·{" "}
              {g.split_mode === "each" ? "everyone pays their share" : `${g.host_name} pays for everyone`}
            </p>
          </div>
          <Badge tone={groupStatusTone(g)}>{groupStatusLabel(g)}</Badge>
        </div>
        {timed && arrival(timed) && <p className="text-lg"><ArrivalTime order={timed} /></p>}
        {g.status === "open" && (
          <div className="flex flex-wrap items-center gap-3">
            <CodeChip code={g.code} />
            <ShareButton text={`Join my Yummy Chops group order at ${g.restaurant.name}, code ${g.code}:`} url={`${origin}/group?code=${g.code}`} label="Invite friends" />
            <span className="text-xs text-muted">{g.members.length}/{g.max_members} people · open until {formatTime(g.expires_at)}</span>
          </div>
        )}
        {g.cancel_reason && <p className="text-sm font-semibold text-danger">{g.cancel_reason}</p>}
      </Card>
      {/* Only the host can open the order itself: everybody sees here what comes back of their own money, also when they paid
          too late or for a share that was paid already, which the list of shares does not say. */}
      {g.order && (
        <RefundCards orderId={g.order.id} news={g} late={!iPaid}
          expected={iPaid && (g.status === "cancelled" || ["refund_pending", "partially_refunded", "refunded"].includes(g.order.status))} />
      )}

      {g.status === "open" && (
        <Card className="space-y-3 p-5">
          <h2 className="text-lg font-extrabold">Add your items</h2>
          {menu.isLoading ? <Skeleton className="h-40" /> : menu.data ? (
            <div className="space-y-4">
              {menu.data.sections.map((s) => (
                <section key={s.category.id} aria-label={s.category.name}>
                  <h3 className="mb-2 text-sm font-bold text-muted">{s.category.name}</h3>
                  <div className="grid gap-2 sm:grid-cols-2">
                    {s.items.map((item) => (
                      <button key={item.id} type="button" disabled={!item.is_available || lines.isPending} onClick={() => setSelected(item.id)}
                        className="flex items-center justify-between gap-3 rounded-lg border border-border p-3 text-left text-sm hover:border-primary disabled:opacity-50">
                        <span className="min-w-0">
                          <span className="block font-semibold">{item.name}</span>
                          <Price kobo={item.price_kobo} className="text-muted" />
                          {!item.is_available ? <span className="block font-semibold">Sold out</span>
                            : item.stock_left != null && <span className="block font-semibold text-warning">Only {item.stock_left} left</span>}
                        </span>
                        <Plus className="size-4 shrink-0 text-primary" aria-hidden="true" />
                        <span className="sr-only">Add {item.name}</span>
                      </button>
                    ))}
                  </div>
                </section>
              ))}
            </div>
          ) : <ErrorState message={menu.error?.message ?? "The menu isn't available right now."} onRetry={() => menu.refetch()} />}
        </Card>
      )}
      {chosen && menu.data && (
        <ItemDialog key={chosen.id} item={chosen} groups={menu.data.option_groups} restaurantId={g.restaurant.id} restaurantName={g.restaurant.name}
          allergies={{ value: allergies ?? allergiesSaid(myCartLines(g)), onChange: setAllergies }}
          onClose={() => setSelected(null)} onAdd={(line) => lines.mutate([...myCartLines(g), line])} />
      )}

      <Card className="space-y-4 p-5">
        <div className="flex items-center justify-between gap-3">
          <h2 className="text-lg font-extrabold">Everyone&apos;s items</h2>
          <span className="text-sm text-muted">{beforeOrder ? `about ${formatNaira(g.estimated_items_kobo)}` : ""}</span>
        </div>
        <GroupItems group={g} busy={lines.isPending} onRemove={g.status === "open" ? (lineId) => lines.mutate(myCartLines(g, lineId)) : undefined} />
        {g.status === "open" && me && <Toggle checked={me.ready} disabled={ready.isPending} onChange={(v) => ready.mutate(v)} label="I'm done choosing" />}
      </Card>

      {g.is_host && beforeOrder && (
        <Card className="space-y-4 p-5">
          <h2 className="text-lg font-extrabold">Place the order</h2>
          <div role="radiogroup" aria-label="Who pays" className="grid gap-2 sm:grid-cols-2">
            {([["each", "Everyone pays their share"], ["host", "I'll pay for everyone"]] as const).map(([mode, label]) => (
              <button key={mode} type="button" role="radio" aria-checked={g.split_mode === mode} onClick={() => split.mutate(mode)}
                className={cn("rounded-xl border-2 p-3 text-left text-sm font-semibold", g.split_mode === mode ? "border-primary bg-primary-soft" : "border-border")}>
                {label}
              </button>
            ))}
          </div>
          {lastTime && (
            <IfUnavailableChoice heading="h3" className="font-semibold" note="This counts for everyone in the group." value={ifSoldOut ?? lastTime}
              disabled={place.isPending} onChange={setIfSoldOut} />
          )}
          {g.fulfillment === "pickup" && (
            <Field label="Your phone number" htmlFor="group-phone" hint="The shop calls it about the order. Most vouchers need it as well."
              error={number.trim() && !contact ? phoneProblem(number) ?? undefined : undefined}>
              <Input id="group-phone" value={number} onChange={(e) => setPhone(e.target.value)} placeholder="0803 000 0000" inputMode="tel"
                autoComplete="tel" maxLength={20} />
            </Field>
          )}
          <Field label="Voucher (optional)" htmlFor="group-voucher">
            <Input id="group-voucher" value={voucher} onChange={(e) => setVoucher(e.target.value)} className="uppercase" autoComplete="off" />
          </Field>
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" className="min-h-11" loading={lock.isPending} onClick={() => lock.mutate(g.status === "open")}>
              {g.status === "open" ? <><Lock className="size-4" aria-hidden="true" /> Lock the cart</> : <><LockOpen className="size-4" aria-hidden="true" /> Unlock</>}
            </Button>
            <Button className="min-h-11" loading={place.isPending} disabled={!g.lines.length} onClick={() => place.mutate()}>Place group order</Button>
          </div>
          <p className="text-xs text-muted">
            {g.members.filter((m) => m.ready).length} of {g.members.length} ready. Lock the cart when everyone has chosen so nothing
            changes while you check out. Prices are confirmed when you place the order.
          </p>
          <div className="border-t border-border pt-3">
            <Button variant="ghost" className="min-h-11 text-danger!" onClick={() => { cancel.reset(); setAsking("cancel"); }}>Cancel group order</Button>
          </div>
        </Card>
      )}
      {!g.is_host && beforeOrder && (
        <Button variant="ghost" className={cn("min-h-11", LONG_LABEL)} onClick={() => { leave.reset(); setAsking("leave"); }}>Leave this group order</Button>
      )}
      {beforeOrder && asking === "cancel" && (
        <Question title="Cancel it for everybody?" yes="Yes, cancel it" no="Keep it" action={cancel} onClose={() => setAsking(null)}>What they chose is lost.</Question>
      )}
      {beforeOrder && asking === "leave" && (
        <Question title="Leave this group order?" yes="Yes, leave" no="Stay" action={leave} onClose={() => setAsking(null)}>What you chose is taken out of it.</Question>
      )}

      {g.status === "ordered" && (
        <div ref={bill} className="scroll-mt-20 space-y-3">
          {placed && groupIsUnpaid(g) && (
            <p role="status" className="rounded-md bg-secondary-soft p-3 text-sm font-semibold text-secondary">
              The order is placed. {g.restaurant.name} gets it once {g.split_mode === "host" ? "you have" : "everybody has"} paid.
            </p>
          )}
          <GroupBill group={g}>
            {(g.can_pay || g.can_cover_rest) && (
              <div className="space-y-3 border-t border-border pt-3">
                <HowToPay className="text-sm" />
                {g.can_pay && g.my_share && (
                  <Button block size="lg" loading={pay.isPending && pay.variables === false} onClick={() => pay.mutate(false)}>
                    Pay my share · {formatNaira(g.my_share.amount_kobo)}
                  </Button>
                )}
                {g.can_cover_rest && (
                  <Button block variant="outline" className="min-h-11" loading={pay.isPending && pay.variables === true} onClick={() => pay.mutate(true)}>
                    Pay the rest · {formatNaira(g.remaining_kobo)}
                  </Button>
                )}
              </div>
            )}
            {g.split_mode === "each" && g.my_share?.status === "paid" && g.remaining_kobo > 0 && (
              <p className="text-sm text-secondary">You&apos;ve paid your share. Waiting for the others.</p>
            )}
            {g.split_mode === "host" && g.is_host && groupIsUnpaid(g) && (
              <div className="space-y-3 border-t border-border pt-3">
                <HowToPay className="text-sm" />
                <Button block size="lg" loading={hostPays.isPending} onClick={() => hostPays.mutate()}>Pay {formatNaira(g.total_kobo)}</Button>
              </div>
            )}
            {g.is_host && g.order && <Link href={`/orders/${g.order.id}`} className="inline-flex min-h-11 items-center text-sm font-bold text-primary underline">Track the order</Link>}
          </GroupBill>
        </div>
      )}

      {error && (error instanceof ApiError ? <PayProblem error={error} /> : <p className="text-sm font-semibold text-danger" role="alert">{errorText(error)}</p>)}
    </div>
  );
}

/** Asked before something that can't be taken back. What went wrong stands in it as well: it covers the page. */
function Question({ title, yes, no, action, onClose, children }: {
  title: string; yes: string; no: string; onClose: () => void; children: ReactNode;
  action: { mutate: () => void; isPending: boolean; error: Error | null };
}) {
  const size = cn("min-h-12", LONG_LABEL);
  return (
    <Sheet open onClose={onClose} title={title} footer={
      <>
        <Button variant="danger" block size="lg" className={size} loading={action.isPending} onClick={() => action.mutate()}>{yes}</Button>
        <Button variant="ghost" block size="lg" className={size} onClick={onClose}>{no}</Button>
      </>
    }>
      <div className="space-y-3">
        <p className="text-sm">{children}</p>
        <Problem error={action.error} />
      </div>
    </Sheet>
  );
}
