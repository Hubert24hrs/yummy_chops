"use client";

import { ApiError, formatNaira, type MenuItem, type OptionGroup, type Order, type OrderChange, type PricedLine, type SoldOutReport } from "@gudmeal/api-client";
import { Button, ErrorState, Field, Input, Price, Select, Skeleton, Textarea, cn } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { Clock, Info, MessageCircleQuestion } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Dialog } from "@/components/dialog";
import { useApi } from "@/lib/api";
import { has } from "@/lib/menu";
import { countdown, useNow } from "@/lib/now";
import { linesKey } from "@/lib/orders";
import { howMany, shopWords } from "@/lib/words";

const waiting = (order: Order) => (order.changes ?? []).filter((c) => c.state === "waiting");

/** The places in `lines` that the customer is not being asked about: there is one question at a time for each. */
export const freeLines = (order: Order) => order.lines.flatMap((_, i) => (waiting(order).some((c) => c.line === i) ? [] : [i]));

/** Without so many of this line there is no order any more, so the server cancels it (`without` in domain/changes.py). */
const isAll = ({ lines }: Order, line: number | null | undefined, missing: number) =>
  line != null && missing >= (lines[line]?.quantity ?? Infinity) && lines.every((l, i) => i === line || l.line_total_kobo <= 0);

/** "You have it after all" is over once the same thing is reported again. What came off the order, or was replaced, stays so. */
const stillTrue = (change: OrderChange, i: number, all: OrderChange[]) => change.state !== "withdrawn"
  || !all.slice(i + 1).some((later) => later.item_id === change.item_id && later.options.join() === change.options.join());

/** What was sold out since the shop took the order: what the customer is still choosing, and how the rest ended. */
export function SoldOutThings({ order, busy, onFound }: { order: Order; busy: boolean; onFound: (change: OrderChange) => void }) {
  const open = waiting(order);
  const decided = (order.changes ?? []).filter(stillTrue).filter((c) => c.state !== "waiting");
  return (
    <>
      {open.map((change) => (
        <div key={change.id} className="space-y-2 rounded-md border-2 border-warning bg-accent-soft p-3 text-sm">
          <p className="flex items-start gap-2 font-semibold">
            <MessageCircleQuestion className="size-5 shrink-0" aria-hidden="true" /> <span className="min-w-0 break-words">{change.text}</span>
          </p>
          {change.replacement && (
            <p className="break-words">
              You offered {change.replacement.quantity}× {[change.replacement.name, ...change.replacement.selection_labels].join(" · ")} instead.
            </p>
          )}
          <TimeToChoose change={change} />
          <p>{isAll(order, change.line, change.quantity) ? "Without an answer the order is cancelled: nothing else is in it." : "You can mark the order ready after that."}</p>
          <Button variant="outline" className="min-h-11 max-w-full" disabled={busy} onClick={() => onFound(change)}
            aria-label={open.length > 1 ? `We have it after all: ${change.name}` : undefined}><span className="whitespace-normal">We have it after all</span></Button>
        </div>
      ))}
      {decided.length > 0 && (
        <ul className="space-y-1 text-xs" aria-label="What was sold out">
          {decided.map((change) => (
            <li key={change.id} className="flex items-start gap-1.5"><Info className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" /> <span className="min-w-0 break-words">{change.text}</span></li>
          ))}
        </ul>
      )}
    </>
  );
}

/** By this computer's clock, so only while that makes sense: the text above says the time as the server has it. */
function TimeToChoose({ change }: { change: OrderChange }) {
  const until = Date.parse(change.answer_by ?? "");
  const left = Math.ceil((until - useNow()) / 1000);
  if (!(left > 0 && left * 1000 <= until - Date.parse(change.asked_at) + 1000)) return null;
  return <p role="timer" className="flex items-center gap-2 font-semibold tabular-nums"><Clock className="size-4 shrink-0" aria-hidden="true" /> {countdown(left)} left to choose</p>;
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
const MOST_LETTERS = 300;

/** What can be offered: first the same dish with another choice, then what is on the same shelf. The order has its own dish
 * already, so that one can be offered also when it took the last ones that the shop counted. */
function offers(items: MenuItem[], gone: PricedLine): MenuItem[] {
  const shelf = items.find((i) => i.id === gone.item_id)?.category_id;
  const near = (i: MenuItem) => (i.id === gone.item_id ? 0 : i.category_id === shelf ? 1 : 2);
  return items
    .filter((i) => i.is_active && !i.requires_prescription
      && (i.id === gone.item_id ? i.option_group_ids.length > 0 && (i.is_available || i.stock_left === 0) : i.is_available))
    .sort((a, b) => near(a) - near(b));
}

/** "Something is sold out", after the shop took the order: which thing, how many of them, and what the customer can have
 * instead. The customer decides, unless they said at checkout what to do then. */
export function SoldOutDialog({ order, rid, busy, error, onClose, onReport }: {
  order: Order; rid: string; busy: boolean; error: Error | null; onClose: () => void; onReport: (report: Omit<SoldOutReport, "id">) => void;
}) {
  const api = useApi();
  const words = shopWords(order.vertical);
  const asks = !["remove", "cancel"].includes(order.if_unavailable ?? "ask");
  const cancels = order.if_unavailable === "cancel";
  const menu = useQuery({ queryKey: ["menu", rid], queryFn: () => api.partner.menu(rid), enabled: asks });

  // `lines`: what the order had when somebody picked the line. When it changes, the place may be another thing's.
  const lines = linesKey(order);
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
  const unfit = groups.filter((g) => chosen(g).length < g.min_select || chosen(g).length > g.max_select);
  const sameDish = !!offer && offer.id === gone?.item_id;

  /** What has to be chosen before it can be sent. A list of choices is often called "Choose your protein". */
  const todo = [!gone && "what is sold out", ranOut && "what you offer", ...unfit.map((g) => g.name.replace(/^choose /i, ""))].filter(Boolean);
  const all = isAll(order, at, missing);
  /** The report itself cancels the order: nobody is asked. */
  const ends = cancels || (!asks && all);

  // What the server said was about the form as it was sent.
  const problem = form.changed ? null : error;
  const dearer = problem instanceof ApiError && problem.code === "dearer_replacement" ? problem : null;
  const send = (samePrice: boolean) => {
    if (at === null || !gone) return;
    setForm((old) => ({ ...old, changed: false }));
    onReport({
      line: at, item_id: gone.item_id, quantity: missing, note: form.note.trim() || null, sold_out: form.offMenu && !sameDish,
      ...(offer && {
        replacement: { item_id: offer.id, selections: groups.filter((g) => chosen(g).length).map((g) => ({ group_id: g.id, choice_ids: chosen(g) })) },
        same_price: samePrice,
      }),
    });
  };
  const choose = (g: OptionGroup, id: string) => {
    const now = chosen(g);
    const next = now.includes(id) ? now.filter((c) => c !== id) : g.max_select === 1 ? [id] : [...now, id];
    edit({ chosen: { ...form.chosen, [g.id]: next } });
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
            <p>The customer pays nothing more. You give the difference.</p>
            <div className="flex flex-wrap gap-2">
              <Button variant="secondary" className="min-h-11" disabled={busy || !gone} onClick={() => send(true)}>Offer it for the same price</Button>
              <Button variant="outline" className="min-h-11" disabled={busy} onClick={() => edit({ offer: null, chosen: {} })}>Choose something else</Button>
            </div>
          </div>
        ) : problem && <p role="alert" className="text-sm font-semibold text-danger">{problem.message}</p>}
        <div className="flex flex-wrap items-center justify-end gap-2">
          {todo.length > 0 && <p id={`todo-${order.id}`} className="min-w-0 flex-1 basis-40 break-words text-sm text-muted">Choose first: {todo.join(", ")}</p>}
          <Button variant="ghost" className="min-h-11" onClick={onClose}>Go back</Button>
          <Button variant={ends ? "danger" : "primary"} className="min-h-11" loading={busy} disabled={todo.length > 0 || !!dearer}
            aria-describedby={todo.length > 0 ? `todo-${order.id}` : undefined}
            onClick={() => send(false)}>{ends ? "Cancel the order and refund" : asks ? "Ask the customer" : "Take it off and refund"}</Button>
        </div>
      </div>
    }>
      <fieldset disabled={busy} className="min-w-0 space-y-4">
        {asks ? (
          <p className="text-sm">
            We ask the customer what to do. {all ? "Without an answer in time the order is cancelled, and they get all their money back: nothing else is in it."
              : "Without an answer in time it comes off the order, and they get that money back."}
          </p>
        ) : (
          <p className="flex items-start gap-2 rounded-md bg-accent-soft p-3 text-sm font-semibold">
            <Info className="size-5 shrink-0" aria-hidden="true" />
            {cancels ? "This customer wants the order cancelled then. They get all the money back."
              : all ? "This customer wants it taken off and refunded. Nothing else is in the order, so it is cancelled, and they get all the money back."
              : "This customer wants it taken off and refunded. If nothing else is in the order, it is cancelled."}
          </p>
        )}
        <fieldset className="min-w-0">
          <legend className="text-sm font-semibold">What is sold out?</legend>
          {order.lines.map((line, i) => (
            <Choice key={i} type="radio" name={`gone-${order.id}`} checked={at === i} disabled={!free.includes(i)}
              onChange={() => edit({ line: { at: i, lines }, missing: null, offer: null, chosen: {} })}>
              <span className="min-w-0 break-words">
                {line.quantity}× {line.name}
                {line.selection_labels.length > 0 && <span className="block text-xs text-muted">{line.selection_labels.join(" · ")}</span>}
                {!free.includes(i) && <span className="block text-xs">The customer is choosing already</span>}
              </span>
            </Choice>
          ))}
        </fieldset>
        {gone && gone.quantity > 1 && (
          <Field label="How many are missing?" htmlFor={`missing-${order.id}`}>
            <Select id={`missing-${order.id}`} value={missing} onChange={(e) => edit({ missing: Number(e.target.value) })}>
              {Array.from({ length: gone.quantity }, (_, i) => i + 1).map((n) => <option key={n} value={n}>{n === gone.quantity ? `All ${n}` : `${n} of ${gone.quantity}`}</option>)}
            </Select>
          </Field>
        )}
        {asks && gone && (
          <fieldset className="min-w-0">
            <legend className="text-sm font-semibold">Offer something else?</legend>
            <p className="text-xs text-muted">The customer gets it only if they say yes.{missing > 1 && ` We offer ${missing} of it.`}</p>
            {menu.isLoading ? <Skeleton className="mt-2 h-24" />
              : !menu.data ? <ErrorState message={menu.error?.message ?? `We couldn't load your ${words.list}.`} onRetry={() => menu.refetch()} />
              : (
                <>
                  <Input type="search" className="mt-2" aria-label={`Search your ${words.list}`} placeholder={`Search your ${words.list}`}
                    value={form.search} onChange={(e) => setForm((old) => ({ ...old, search: e.target.value }))} />
                  <Choice type="radio" name={`offer-${order.id}`} checked={form.offer === null} onChange={() => edit({ offer: null, chosen: {} })}>No, nothing else</Choice>
                  {ranOut && <p role="alert" className="text-sm font-semibold text-danger">What you chose is not there any more. Choose again.</p>}
                  {[...(offer ? [offer] : []), ...found.slice(0, MOST_SHOWN)].map((item) => (
                    <Choice key={item.id} type="radio" name={`offer-${order.id}`} checked={item === offer} onChange={() => edit({ offer: item.id, chosen: {} })}>
                      <span className="min-w-0 break-words">
                        {item.name}
                        <span className="block text-xs text-muted empty:hidden">{[item.brand, item.unit_label, item.id === gone.item_id && "with another choice"].filter(Boolean).join(" · ")}</span>
                      </span>
                      <Price kobo={item.price_kobo} />
                    </Choice>
                  ))}
                  {found.length > MOST_SHOWN && <p className="text-xs text-muted">Type a name to find the other {found.length - MOST_SHOWN}.</p>}
                  {!offer && found.length === 0 && <p className="text-sm text-muted">Nothing that you have now has that name.</p>}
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
                <Choice key={c.id} type={g.max_select === 1 && g.min_select > 0 ? "radio" : "checkbox"} name={`${g.id}-${order.id}`} checked={on}
                  disabled={!c.is_available || (!on && g.max_select > 1 && chosen(g).length >= g.max_select)} onChange={() => choose(g, c.id)}>
                  <span className="min-w-0 break-words">{c.name}{!c.is_available && ` (${words.soldOut.toLowerCase()})`}</span>
                  {c.price_delta_kobo > 0 && <span className="text-muted">+{formatNaira(c.price_delta_kobo)}</span>}
                </Choice>
              );
            })}
          </fieldset>
        ))}
        <Field label="A note for the customer (optional)" htmlFor={`note-${order.id}`}>
          <Textarea id={`note-${order.id}`} value={form.note} maxLength={MOST_LETTERS} placeholder="For example: our supplier did not come today" onChange={(e) => edit({ note: e.target.value })} />
        </Field>
        <div>
          <Choice type="checkbox" checked={form.offMenu && !sameDish} disabled={sameDish} onChange={() => edit({ offMenu: !form.offMenu })}>
            <span className="font-semibold">Take it off the {words.list} too</span>
          </Choice>
          <p className="text-xs text-muted">
            {sameDish ? `You offer the same one, so it stays on your ${words.list}. Switch off the choice that is gone on your ${words.title} page.`
              : gone?.selections.length ? `Then nobody else can order it. Is only one choice gone? Take this tick away, and switch that choice off on your ${words.title} page.`
              : "Then nobody else can order it."}
          </p>
        </div>
      </fieldset>
    </Dialog>
  );
}
