"use client";

import {
  ApiError, formatNaira, formatWhen, idempotentCalls, type MenuItem, type OptionGroup, type Order, type OrderChange, type OrderMove, type PricedLine, type SoldOutReport,
} from "@gudmeal/api-client";
import { Button, Card, ErrorState, Field, Input, Price, Select, Skeleton, Textarea, cn } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { Info } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Dialog, DialogButtons, LONG_LABEL, Refused } from "@/components/dialog";
import { useApi } from "@/lib/api";
import { SAYS_SO } from "@/lib/asking";
import { useCan } from "@/lib/can";
import { inParts } from "@/lib/refunds";
import { useReadAgain, useStep } from "@/lib/step";

type Report = Omit<SoldOutReport, "id">;

const waiting = (order: Order) => (order.changes ?? []).filter((c) => c.state === "waiting");
/** The places in `lines` that the customer is not being asked about: there is one question at a time for each. */
const freeLines = (order: Order) => order.lines.flatMap((_, i) => (waiting(order).some((c) => c.line === i) ? [] : [i]));
const menuOf = (order: Order) => (order.vertical === "food" ? "menu" : "product list");

/** What the shop ran out of after it took the order, and what became of it (ADR-0046). The team can say it for the shop. */
export function SoldOutCard({ order, moves }: { order: Order; moves: OrderMove[] }) {
  const api = useApi();
  const can = useCan();
  const readAgain = useReadAgain();
  const [reporting, setReporting] = useState(false);
  const [onceEach] = useState(() => idempotentCalls("sold-out"));
  const report = useStep(
    (what: Report) => onceEach({ what, before: order.changes?.length }, (id) => api.partner.reportSoldOut(order.restaurant_id, order.id, { ...what, id })),
    async () => { await readAgain(); setReporting(false); },
    readAgain, // the order may have changed meanwhile
  );
  const notReported = reporting ? null : report.error; // while its dialog is open, that says it
  const changes = order.changes ?? [];
  const mayChange = can("orders:intervene");
  // As long as the shop is not finished: then the server offers to mark it as ready, or the customer is being asked.
  const unfinished = waiting(order).length > 0 || moves.some((m) => m.to === "ready_for_pickup");
  const mayReport = mayChange && unfinished && !order.parcel && !order.waybill && freeLines(order).length > 0;
  if (changes.length === 0 && !mayReport && !reporting && !notReported) return null;
  return (
    <Card className="space-y-4 p-5 text-sm">
      <h2 className="font-semibold">Sold out after the order</h2>
      {changes.length > 0
        ? <ul className="space-y-3">{changes.map((change) => <Change key={change.id} order={order} change={change} mayChange={mayChange} />)}</ul>
        : <p className="text-muted">Has the shop run out of something? Say it for them here. What happens then is what the customer chose when they ordered.</p>}
      <Refused error={notReported} />
      {mayReport && <Button variant="outline" className={LONG_LABEL} disabled={report.busy} onClick={() => { report.clear(); setReporting(true); }}>Something is sold out</Button>}
      {reporting && <SoldOutDialog order={order} busy={report.busy} error={report.error} onReport={report.run} onClose={() => setReporting(false)} />}
    </Card>
  );
}

const DECIDED: Record<string, string> = {
  customer: "by the customer", rule: "as the customer chose when they ordered", nobody: "the customer did not answer in time", shop: "the shop has it",
};

function Change({ order, change, mayChange }: { order: Order; change: OrderChange; mayChange: boolean }) {
  const api = useApi();
  const readAgain = useReadAgain();
  // Read again also after a "no": the customer has decided meanwhile.
  const found = useStep(() => api.partner.withdrawSoldOut(order.restaurant_id, order.id, change.id), readAgain, readAgain);
  const open = change.state === "waiting";
  const offer = change.replacement;
  const facts: [what: string, value: ReactNode][] = [
    ["What", `${change.quantity}× ${[change.name, ...(change.options ?? [])].join(" · ")}`],
    ["Reported", formatWhen(change.asked_at)],
    ["Offered instead", offer && `${offer.quantity}× ${[offer.name, ...offer.selection_labels].join(" · ")}, ${formatNaira(offer.line_total_kobo)}`],
    ["May contain, and the customer is allergic to it", change.allergies?.join(", ")],
    ["Note for the customer", change.note && `“${change.note}”`],
    [open ? "The customer can answer until" : "The customer could answer until", change.answer_by && formatWhen(change.answer_by)],
    ["Decided", change.answered_at && `${formatWhen(change.answered_at)}, ${DECIDED[change.answered_by ?? ""] ?? "the order ended first"}`],
    ["Money back", change.refund_kobo > 0 && (
      <>{formatNaira(change.refund_kobo)}<span className="block text-xs text-muted">{inParts(change.refund_parts)}{!change.refund_id && " Not sent yet."}</span></>
    )],
  ];
  return (
    <li className={cn("space-y-2 rounded-md p-3", open ? "border-2 border-warning bg-accent-soft" : "bg-surface-muted")}>
      <p className="break-words font-semibold">{change.text}</p>
      <dl className="space-y-1">
        {facts.map(([what, value]) => value && (
          <div key={what} className="flex flex-wrap justify-between gap-x-3">
            <dt className="text-muted">{what}</dt>
            <dd className="min-w-0 break-words tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      {open && mayChange && (
        <Button variant="outline" className={LONG_LABEL} loading={found.busy} aria-label={`The shop has it after all: ${change.name}`} onClick={() => found.run()}>
          The shop has it after all
        </Button>
      )}
      <Refused error={found.error} />
    </li>
  );
}

function Choice({ type, name, checked, disabled, onChange, children }: {
  type: "radio" | "checkbox"; name?: string; checked: boolean; disabled?: boolean; onChange: () => void; children: ReactNode;
}) {
  return (
    <label className={cn("flex min-h-11 items-center gap-3 py-1.5 text-sm", disabled ? "cursor-not-allowed text-muted" : "cursor-pointer")}>
      <input type={type} name={name} className="size-5 shrink-0 accent-primary" checked={checked} disabled={disabled} onChange={onChange} />
      <span className="flex min-w-0 flex-1 flex-wrap items-baseline justify-between gap-x-3">{children}</span>
    </label>
  );
}

/** So many of a long menu at once: the search finds the others. */
const MOST_SHOWN = 8;

/** What can be offered: first the same thing with another choice, then what is on the same shelf. The order has its own
 * already, so that one can be offered also when it took the last ones that the shop counted. */
function offers(items: MenuItem[], gone: PricedLine): MenuItem[] {
  const shelf = items.find((i) => i.id === gone.item_id)?.category_id;
  const near = (i: MenuItem) => (i.id === gone.item_id ? 0 : i.category_id === shelf ? 1 : 2);
  return items
    .filter((i) => i.is_active && !i.requires_prescription
      && (i.id === gone.item_id ? i.option_group_ids.length > 0 && (i.is_available || i.stock_left === 0) : i.is_available))
    .sort((a, b) => near(a) - near(b));
}
const has = (item: MenuItem, search: string) => {
  const text = [item.name, item.brand, item.unit_label, item.description].join(" ").toLowerCase();
  return search.toLowerCase().split(/\s+/).every((word) => text.includes(word));
};
function howMany({ min_select: min, max_select: max }: OptionGroup): string {
  if (min === max) return `choose ${min}`;
  if (min > 0) return `choose ${min} to ${max}`;
  return max === 1 ? "choose 1 or none" : `choose up to ${max} or none`;
}

/** Which thing, how many of them, and what the customer can have instead: said by the team in the shop's place. */
function SoldOutDialog({ order, busy, error, onReport, onClose }: {
  order: Order; busy: boolean; error: Error | null; onReport: (report: Report) => void; onClose: () => void;
}) {
  const api = useApi();
  const list = menuOf(order);
  const asks = !["remove", "cancel"].includes(order.if_unavailable ?? "ask");
  const cancels = order.if_unavailable === "cancel";
  const menu = useQuery({ queryKey: ["shop-menu", order.restaurant_id], queryFn: () => api.partner.menu(order.restaurant_id), enabled: asks, ...SAYS_SO });

  // `lines`: what the order had when somebody picked the line. When it changes, the place may be another thing's.
  const lines = JSON.stringify(order.lines.map((l) => [l.item_id, l.quantity, l.selections]));
  const [form, setForm] = useState({
    line: order.lines.length === 1 ? { at: 0, lines } : null, missing: null as number | null, offer: null as string | null,
    chosen: {} as Record<string, string[]>, search: "", note: "", offMenu: true, changed: false,
  });
  const edit = (what: Partial<typeof form>) => setForm((old) => ({ ...old, ...what, changed: true }));

  const free = freeLines(order);
  const at = form.line?.lines === lines && free.includes(form.line.at) ? form.line.at : null;
  const gone = at === null ? null : order.lines[at]!;
  const missing = gone ? Math.min(form.missing ?? gone.quantity, gone.quantity) : 0;

  const candidates = gone && menu.data ? offers(menu.data.items, gone) : [];
  const offer = asks ? candidates.find((i) => i.id === form.offer) : undefined;
  const ranOut = !!gone && !!menu.data && form.offer !== null && !offer; // meanwhile
  const found = candidates.filter((i) => i !== offer && has(i, form.search.trim()));
  const groups = (offer?.option_group_ids ?? []).flatMap((id) => menu.data?.option_groups.filter((g) => g.id === id) ?? []);
  const chosen = (g: OptionGroup) => g.choices.filter((c) => form.chosen[g.id]?.includes(c.id)).map((c) => c.id);
  const fits = groups.every((g) => chosen(g).length >= g.min_select && chosen(g).length <= g.max_select);
  const sameThing = !!offer && offer.id === gone?.item_id;

  const problem = form.changed ? null : error; // it was about the form as it was sent
  const dearer = problem instanceof ApiError && problem.code === "dearer_replacement" ? problem : null;
  const send = (samePrice: boolean) => {
    if (at === null || !gone) return;
    setForm((old) => ({ ...old, changed: false }));
    onReport({
      line: at, item_id: gone.item_id, quantity: missing, note: form.note.trim() || null, sold_out: form.offMenu && !sameThing,
      ...(offer && {
        replacement: { item_id: offer.id, selections: groups.filter((g) => chosen(g).length).map((g) => ({ group_id: g.id, choice_ids: chosen(g) })) },
        same_price: samePrice,
      }),
    });
  };
  const choose = (g: OptionGroup, id: string) => {
    const now = chosen(g);
    edit({ chosen: { ...form.chosen, [g.id]: now.includes(id) ? now.filter((c) => c !== id) : g.max_select === 1 ? [id] : [...now, id] } });
  };

  return (
    <Dialog onClose={onClose} title={`Something is sold out in #${order.short_code}`} footer={
      <div className="space-y-3">
        {dearer ? (
          <div role="alert" className="space-y-2 rounded-md bg-accent-soft p-3 text-sm">
            <p className="font-semibold">
              {typeof dearer.details.difference_kobo === "number"
                ? `It costs ${formatNaira(dearer.details.difference_kobo)} more. Offer it for the same price?` : dearer.message}
            </p>
            <p>The customer pays nothing more. The shop gives the difference, so ask them first.</p>
            <div className="flex flex-wrap gap-2">
              <Button variant="secondary" className={LONG_LABEL} disabled={busy || !gone} onClick={() => send(true)}>Offer it for the same price</Button>
              <Button variant="outline" className={LONG_LABEL} disabled={busy} onClick={() => edit({ offer: null, chosen: {} })}>Choose something else</Button>
            </div>
          </div>
        ) : <Refused error={problem} />}
        <DialogButtons onClose={onClose} close={cancels ? "Keep the order" : undefined}>
          <Button variant={cancels ? "danger" : "primary"} className={LONG_LABEL} loading={busy} disabled={!gone || !fits || ranOut || !!dearer} onClick={() => send(false)}>
            {cancels ? "Cancel the order and refund" : asks ? "Ask the customer" : "Take it off and refund"}
          </Button>
        </DialogButtons>
      </div>
    }>
      <fieldset disabled={busy} className="min-w-0 space-y-4">
        {asks ? <p className="text-sm">We ask the customer what to do. Without an answer in time it comes off the order, and they get that money back.</p> : (
          <p className="flex items-start gap-2 rounded-md bg-accent-soft p-3 text-sm font-semibold">
            <Info className="size-5 shrink-0" aria-hidden="true" />
            {cancels ? "This customer wants the order cancelled then. They get all the money back." : "This customer wants it taken off and refunded. If nothing else is in the order, it is cancelled."}
          </p>
        )}
        <fieldset className="min-w-0">
          <legend className="text-sm font-semibold">What is sold out?</legend>
          {order.lines.map((line, i) => (
            <Choice key={i} type="radio" name="gone" checked={at === i} disabled={!free.includes(i)} onChange={() => edit({ line: { at: i, lines }, missing: null, offer: null, chosen: {} })}>
              <span className="min-w-0 break-words">
                {line.quantity}× {line.name}
                {!!line.selection_labels?.length && <span className="block text-xs text-muted">{line.selection_labels.join(" · ")}</span>}
                {!free.includes(i) && <span className="block text-xs">The customer is choosing already</span>}
              </span>
            </Choice>
          ))}
        </fieldset>
        {gone && gone.quantity > 1 && (
          <Field label="How many are missing?" htmlFor="missing">
            <Select id="missing" value={missing} onChange={(e) => edit({ missing: Number(e.target.value) })}>
              {Array.from({ length: gone.quantity }, (_, i) => i + 1).map((n) => <option key={n} value={n}>{n === gone.quantity ? `All ${n}` : `${n} of ${gone.quantity}`}</option>)}
            </Select>
          </Field>
        )}
        {asks && gone && (
          <fieldset className="min-w-0">
            <legend className="text-sm font-semibold">Offer something else?</legend>
            <p className="text-xs text-muted">Ask the shop what they have. The customer gets it only if they say yes.{missing > 1 && ` We offer ${missing} of it.`}</p>
            {menu.isLoading ? <Skeleton className="mt-2 h-24" />
              : !menu.data ? <ErrorState message={menu.error?.message ?? `We couldn't load the shop's ${list}.`} onRetry={() => menu.refetch()} />
              : (
                <>
                  <Input type="search" className="mt-2" aria-label={`Search the shop's ${list}`} placeholder={`Search the shop's ${list}`}
                    value={form.search} onChange={(e) => setForm((old) => ({ ...old, search: e.target.value }))} />
                  <Choice type="radio" name="offer" checked={form.offer === null} onChange={() => edit({ offer: null, chosen: {} })}>No, nothing else</Choice>
                  {ranOut && <p role="alert" className="text-sm font-semibold text-danger">What you chose is not there any more. Choose again.</p>}
                  {[...(offer ? [offer] : []), ...found.slice(0, MOST_SHOWN)].map((item) => (
                    <Choice key={item.id} type="radio" name="offer" checked={item === offer} onChange={() => edit({ offer: item.id, chosen: {} })}>
                      <span className="min-w-0 break-words">
                        {item.name}
                        <span className="block text-xs text-muted empty:hidden">{[item.brand, item.unit_label, item.id === gone.item_id && "with another choice"].filter(Boolean).join(" · ")}</span>
                      </span>
                      <Price kobo={item.price_kobo} />
                    </Choice>
                  ))}
                  {found.length > MOST_SHOWN && <p className="text-xs text-muted">Type a name to find the other {found.length - MOST_SHOWN}.</p>}
                  {!offer && found.length === 0 && <p className="text-sm text-muted">Nothing that the shop has now has that name.</p>}
                </>
              )}
          </fieldset>
        )}
        {groups.map((g) => (
          <fieldset key={g.id} className="min-w-0">
            <legend className="text-sm font-semibold">{g.name} <span className="font-normal text-muted">({howMany(g)})</span></legend>
            {g.choices.map((c) => {
              const on = chosen(g).includes(c.id);
              // A radio button can't be switched off again, so only a choice that must be made is one.
              return (
                <Choice key={c.id} type={g.max_select === 1 && g.min_select > 0 ? "radio" : "checkbox"} name={g.id} checked={on}
                  disabled={!c.is_available || (!on && g.max_select > 1 && chosen(g).length >= g.max_select)} onChange={() => choose(g, c.id)}>
                  <span className="min-w-0 break-words">{c.name}{!c.is_available && " (sold out)"}</span>
                  {c.price_delta_kobo > 0 && <span className="text-muted">+{formatNaira(c.price_delta_kobo)}</span>}
                </Choice>
              );
            })}
          </fieldset>
        ))}
        <Field label="A note for the customer (optional)" htmlFor="sold-out-note">
          <Textarea id="sold-out-note" value={form.note} maxLength={300} onChange={(e) => edit({ note: e.target.value })} />
        </Field>
        <div>
          <Choice type="checkbox" checked={form.offMenu && !sameThing} disabled={sameThing} onChange={() => edit({ offMenu: !form.offMenu })}>
            <span className="font-semibold">Take it off the shop&apos;s {list} too</span>
          </Choice>
          <p className="text-xs text-muted">
            {sameThing ? `The same thing is offered with another choice, so it stays on the ${list}.`
              : `Then nobody else can order it, until the shop puts it back.${gone?.selection_labels?.length ? " Is only one choice of it gone? Then take this tick away." : ""}`}
          </p>
        </div>
      </fieldset>
    </Dialog>
  );
}
