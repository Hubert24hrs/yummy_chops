"use client";

import { formatWhen, type ScorePart, type ShopOrderCounts, type ShopRecord } from "@gudmeal/api-client";
import { Card, EmptyState, ErrorState, Select, Skeleton } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { Phone } from "lucide-react";
import Link from "next/link";
import { use, useState } from "react";
import { CantOpen } from "@/components/cant-open";
import { CountsForShop } from "@/components/counts-for-shop";
import { Figure, FigureRows, minutes, percent } from "@/components/figure";
import { useApi } from "@/lib/api";
import { SAYS_SO } from "@/lib/asking";
import { useCan } from "@/lib/can";
import { usePageName } from "@/lib/title";
import { ShopStatus, ShopStep, TakesOrders, shopName } from "../shop-status";
import { ShopPeople } from "./people";

/** How reliable a shop is: its score and what that is made of, its figures, and the orders that counted against it (ADR-0043). */
export default function ShopPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const api = useApi();
  const can = useCan();
  const [days, setDays] = useState<number>();
  // The score is over the days that the settings say, which the server takes without `days`. Only the figures can be of others.
  const over = (n?: number) => ({ queryKey: ["shop-record", id, n ?? null], queryFn: () => api.admin.restaurantRecord(id, n), ...SAYS_SO });
  const usual = useQuery(over());
  const others = useQuery({ ...over(days), enabled: days !== undefined });
  const record = days === undefined ? usual.data : others.data;
  const list = useQuery({ queryKey: ["admin-restaurants"], queryFn: () => api.admin.restaurants(), ...SAYS_SO }); // where it is, and its number
  const shop = list.data?.find((r) => r.id === id);
  const name = usual.data ? shopName(shop ?? usual.data.restaurant) : "";
  usePageName(name);
  if (!usual.data) {
    return usual.isFetching ? <Skeleton className="h-96" /> : <CantOpen what="shop" error={usual.error} list={["/restaurants", "All shops"]} onRetry={() => usual.refetch()} />;
  }

  const { restaurant, days: scored } = usual.data;
  const phones = [["Call the shop", shop?.phone], ["Call the manager", shop?.manager_phone]].filter(([, number]) => number);
  return (
    <div tabIndex={-1} className="space-y-6 outline-none">
      <div>
        <Link href="/restaurants" className="inline-flex min-h-11 items-center text-sm font-semibold text-primary-strong">All shops</Link>
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="min-w-0 break-words font-display text-3xl">{name}</h1>
          <ShopStatus status={restaurant.status} />
          {shop && restaurant.status === "active" && <TakesOrders shop={shop} />}
          <div className="ml-auto"><ShopStep id={id} name={name} status={restaurant.status} /></div>
        </div>
        {!shop && list.isError && <ErrorState message={list.error.message} onRetry={() => list.refetch()} />}
        {shop && <p className="break-words text-sm text-muted">{[shop.address, shop.business_id && `Business ${shop.business_id}`].filter(Boolean).join(" · ")}</p>}
        {phones.length > 0 && (
          <p className="flex flex-wrap gap-x-4 text-sm font-semibold text-primary-strong">
            {phones.map(([what, number]) => (
              <a key={what} href={`tel:${number}`} className="inline-flex min-h-11 items-center gap-1"><Phone className="size-4 shrink-0" aria-hidden="true" /> {what}: {number}</a>
            ))}
          </p>
        )}
      </div>
      {usual.isError && <ErrorState message={usual.error.message} onRetry={() => usual.refetch()} />}
      <Score record={usual.data} />
      <section aria-labelledby="how-it-does" className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 id="how-it-does" className="font-display text-2xl">How it is doing</h2>
          <div className="w-44 max-w-full">
            <Select aria-label="Figures of" value={days ?? scored} onChange={(e) => setDays(Number(e.target.value) === scored ? undefined : Number(e.target.value))}>
              {[...new Set([7, 30, 90, scored])].sort((a, b) => a - b).map((n) => <option key={n} value={n}>The last {n} days</option>)}
            </Select>
          </div>
        </div>
        {days !== undefined && others.isError && <ErrorState message={others.error.message} onRetry={() => others.refetch()} />}
        {days !== undefined && others.isPending && <Skeleton className="h-64" />}
        {record && (
          <>
            <Figures record={record} />
            <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-2">
              <Counts orders={record.figures.orders} />
              <div className="space-y-4">
                <Card className="p-5 text-sm">
                  <h3 className="mb-2 font-semibold">Why it turned orders down or called them off</h3>
                  <FigureRows rows={record.figures.reasons.map((r) => [r.text, r.count])} none="It turned nothing down and called nothing off." />
                </Card>
                <Card className="p-5 text-sm">
                  <h3 className="mb-2 font-semibold">What customers complained about</h3>
                  <FigureRows rows={Object.entries(record.complaints).map(([what, n]) => [COMPLAINTS[what] ?? what.replaceAll("_", " "), n])} none="No complaints." />
                  {can("support:manage") && (
                    <Link href={`/support?show=every&shop=${encodeURIComponent(id)}`} className="mt-2 inline-flex min-h-11 items-center font-semibold text-primary-strong">
                      Requests about this shop, and what it said to them
                    </Link>
                  )}
                </Card>
              </div>
            </div>
            <Counted record={record} />
          </>
        )}
      </section>
      {can("users:manage_roles") && <ShopPeople id={id} />}
    </div>
  );
}

/** What the score is made of, each part with what it is measured by. */
function Score({ record: { reliability: r, rules, days, rating, rating_count: ratings } }: { record: ShopRecord }) {
  const parts: [part: ScorePart, name: string, measure: string][] = [
    ["accepting", "It takes its orders", "Turning one down, or not answering in time, counts against it."],
    ["keeping", "It keeps the orders it took", "And does not call them off later."],
    ["on_time", "It is ready in time", `At most ${rules.late_tolerance_minutes} minutes after the time it said first.`],
    ["correct", "It makes no mistakes", "Nothing missing or wrong that it had to pay for."],
    ["rating", "Customers like it", ratings ? `${rating.toFixed(1)} of 5 stars, from ${ratings === 1 ? "1 rating" : `${ratings} ratings`} in all.` : "Nobody has rated it yet."],
  ];
  return (
    <Card className="space-y-3 p-5 text-sm">
      <h2 className="font-semibold">Score</h2>
      {r.score === null ? (
        <div>
          <p className="font-display text-2xl">Not enough orders yet</p>
          <p className="text-muted">A score needs {rules.min_orders} orders that the shop took, turned down or did not answer. In the last {days} days it had {r.orders}.</p>
        </div>
      ) : (
        <div>
          <p className="font-display text-4xl tabular-nums">{r.score} <span className="font-sans text-base text-muted">of 100</span></p>
          <p className="text-muted">From the orders of the last {days} days that it took, turned down or did not answer: {r.orders}.</p>
        </div>
      )}
      <dl className="divide-y divide-border">
        {parts.map(([part, name, measure]) => (
          <div key={part} className="flex items-center justify-between gap-4 py-2">
            <dt className="min-w-0"><span className="font-semibold">{name}</span><span className="block text-muted">{measure}</span></dt>
            <dd className="shrink-0 text-right">
              <span className="text-lg font-semibold tabular-nums">{percent(r.parts[part]) ?? "No data yet"}</span>
              <span className="block text-xs text-muted">Weight {rules.weights[part]}</span>
            </dd>
          </div>
        ))}
      </dl>
      <p className="text-muted">
        The higher its weight, the more a part counts. A part without data leaves its weight to the others. Only our team sees the score.{" "}
        {rules.affects_listing ? `Under ${rules.low_score} a shop comes after others that are as near to the customer.` : "It does not change what customers see."}
      </p>
    </Card>
  );
}

function Figures({ record: { figures: f, rules, rating, rating_count: ratings } }: { record: ShopRecord }) {
  return (
    <div className="grid grid-cols-1 gap-3 min-[400px]:grid-cols-2 lg:grid-cols-4">
      <Figure label="Orders taken" value={percent(f.acceptance_rate)} hint="Of those it took, turned down or did not answer" />
      <Figure label="Orders kept" value={percent(f.keeping_rate)} hint="Of those it took: not called off later" />
      <Figure label="Late orders" value={percent(f.late_rate)} hint={`Ready more than ${rules.late_tolerance_minutes} minutes after the time it said first`} />
      <Figure label="No mistakes" value={percent(f.correct_rate)} hint="Of the finished ones: nothing missing or wrong" />
      <Figure label="Time to answer" value={minutes(f.accept_minutes)} hint="Half of the orders sooner" />
      <Figure label="Time to get ready" value={minutes(f.prep_minutes)} hint="From taking an order. Half of them sooner" />
      <Figure label="Rating" value={ratings ? `${rating.toFixed(1)} of 5` : null} hint={ratings === 1 ? "1 rating in all" : `${ratings} ratings in all`} />
    </div>
  );
}

const COUNTS: [count: keyof ShopOrderCounts, name: string, more?: string][] = [
  ["received", "Orders that reached it"], ["accepted", "Taken"], ["rejected", "Turned down"], ["unanswered", "Not answered in time"],
  ["called_off", "Called off after it took them", "It could not finish them, or something was sold out."],
  ["cancelled_by_customers", "Cancelled by customers", "For a reason of their own. They don't count against the shop."],
  ["sold_out", "Something was sold out", "After it had taken the order."], ["late", "Late"], ["completed", "Finished"],
  ["wrong", "Something missing or wrong", "The shop paid for it."], ["not_counted", "Left out by our team", "They count neither for nor against it."],
];
function Counts({ orders }: { orders: ShopOrderCounts }) {
  return (
    <Card className="p-5 text-sm">
      <h3 className="font-semibold">Its orders</h3>
      <dl className="divide-y divide-border">
        {COUNTS.filter(([count]) => orders[count] !== undefined).map(([count, name, more]) => (
          <div key={count} className="flex items-center justify-between gap-4 py-2">
            <dt className="min-w-0">{name}{more && <span className="block text-xs text-muted">{more}</span>}</dt>
            <dd className="text-base font-semibold tabular-nums">{orders[count]}</dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}

/** What a customer can complain about, in the words they chose it by. */
const COMPLAINTS: Record<string, string> = {
  missing_item: "Something is missing", wrong_order: "The wrong thing came", damaged: "It came damaged or spilled", quality: "Not good, or not fresh",
  substitution: "Something was replaced without asking", shop: "The shop",
};

/** Every order that counted against the shop, for whoever wants to look into it. */
function Counted({ record: { counted, counted_total: total, days } }: { record: ShopRecord }) {
  return (
    <section aria-labelledby="counted" className="space-y-3">
      <div>
        <h3 id="counted" className="font-semibold">Orders that counted against it</h3>
        <p className="text-sm text-muted">In the last {days} days. If one was not the shop&apos;s fault, leave it out: then it does not count in the figures and the score.</p>
      </div>
      {counted.length === 0 ? <EmptyState title="No order counted against it" /> : (
        <ul className="grid grid-cols-1 items-start gap-3 lg:grid-cols-2">
          {counted.map((o) => (
            <li key={o.order_id} className="space-y-2 break-words rounded-md border border-border bg-surface p-4 text-sm">
              <p className="flex flex-wrap items-center justify-between gap-x-3">
                <Link href={`/orders/${o.order_id}`} className="inline-flex min-h-11 items-center font-semibold text-primary-strong">Order #{o.code}</Link>
                <span className="text-xs text-muted">{formatWhen(o.at)}</span>
              </p>
              {o.text.map((why) => <p key={why}>{why}</p>)}
              {o.reason && <p className="text-muted">Reason: {o.reason}</p>}
              <CountsForShop id={o.order_id} code={o.code} left={o.not_counted} />
            </li>
          ))}
        </ul>
      )}
      {total > counted.length && <p className="text-sm text-muted">These are the latest {counted.length} of {total}.</p>}
    </section>
  );
}
