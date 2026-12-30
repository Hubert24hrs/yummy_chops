"use client";

import type { CartLine, MenuItem, OptionGroup, OptionSelection } from "@gudmeal/api-client";
import { formatNaira } from "@gudmeal/api-client";
import { Button, Dialog, Field, Input, Textarea, cn } from "@gudmeal/ui";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { ALLERGIES_MAX, cartKey, roomFor, useCart, withAllergies } from "@/lib/cart";
import { Stepper } from "./stepper";

/** The most of one thing that is added at once. */
const AT_ONCE = 20;

/** Validates option groups exactly as the API does (min/max per group, available choices only). */
export function validateSelections(item: MenuItem, groups: Record<string, OptionGroup>, chosen: Record<string, string[]>): string | null {
  for (const gid of item.option_group_ids) {
    const g = groups[gid];
    if (!g) return "Some options are unavailable";
    if (g.choices.filter((c) => c.is_available).length < g.min_select) return `Nothing is left for “${g.name}”`;
    const gone = g.choices.find((c) => !c.is_available && chosen[gid]?.includes(c.id));
    if (gone) return `${gone.name} is sold out now. Take it off or choose something else`;
    const n = (chosen[gid] ?? []).length;
    if (n < g.min_select || n > g.max_select) {
      return g.min_select === g.max_select ? `Choose ${g.min_select} for “${g.name}”` : `Choose ${g.min_select}–${g.max_select} for “${g.name}”`;
    }
  }
  return null;
}

const stillThere = (g: OptionGroup, ids: string[] = []) => ids.filter((id) => g.choices.some((c) => c.id === id));

export function ItemDialog({ item, groups, restaurantId, restaurantName, onClose, onAdd, goToCart = true, notesFor = "the kitchen", notesHint = "e.g. less pepper, no onions", allergies }: {
  item: MenuItem; groups: Record<string, OptionGroup>; restaurantId: string; restaurantName: string; onClose: () => void;
  /** Who reads the note ("the kitchen", "your shopper") and an example of one. */
  notesFor?: string; notesHint?: string;
  /** Group orders: hand the chosen line to the caller instead of adding it to this device's cart. */
  onAdd?: (line: CartLine) => void;
  /** After "Add to cart" the customer lands on the cart page (false: stay where they are, e.g. on the cart itself). */
  goToCart?: boolean;
  /** Group orders: what this person is allergic to. Checkout asks it, but only the host of a group gets there. */
  allergies?: { value: string; onChange: (text: string) => void };
}) {
  const { add, cart } = useCart();
  const router = useRouter();
  const [picked, setPicked] = useState<Record<string, string[]>>({});
  const [wanted, setWanted] = useState(1);
  const [notes, setNotes] = useState("");

  const itemGroups = item.option_group_ids.map((id) => groups[id]).filter((g): g is OptionGroup => Boolean(g));
  // The menu is read again while this is open. What the shop took off it is not chosen any more: nobody could take it off here.
  const chosen = useMemo(() => Object.fromEntries(Object.values(groups).map((g) => [g.id, stillThere(g, picked[g.id])])), [groups, picked]);
  const extras = useMemo(() => itemGroups.reduce((sum, g) =>
    sum + (chosen[g.id] ?? []).reduce((s, cid) => s + (g.choices.find((c) => c.id === cid)?.price_delta_kobo ?? 0), 0), 0), [chosen, itemGroups]);
  const unit = item.price_kobo + extras;
  const left = item.stock_left ?? null;
  // What is in this cart already counts. A group order has its own basket: the server counts that one.
  const room = onAdd ? left ?? Infinity : roomFor(cart, restaurantId, item);
  // The menu is read again while this is open: there may be less of it by now, or none.
  const quantity = Math.max(1, Math.min(wanted, room));
  const error = !item.is_available ? "Sold out"
    : room < 1 ? (left === 1 ? "The last one is in your cart already" : `The last ${left} are in your cart already`)
    : validateSelections(item, groups, chosen);

  function toggle(g: OptionGroup, choiceId: string) {
    setPicked((prev) => {
      const current = stillThere(g, prev[g.id]);
      if (g.max_select === 1 && !(g.min_select === 0 && current.includes(choiceId))) return { ...prev, [g.id]: [choiceId] };
      if (current.includes(choiceId)) return { ...prev, [g.id]: current.filter((c) => c !== choiceId) };
      if (current.length >= g.max_select) return prev;
      return { ...prev, [g.id]: [...current, choiceId] };
    });
  }

  function addToCart() {
    if (error) return;
    const selections: OptionSelection[] = itemGroups.filter((g) => (chosen[g.id] ?? []).length)
      .map((g) => ({ group_id: g.id, choice_ids: chosen[g.id]! }));
    const labels = itemGroups.flatMap((g) => (chosen[g.id] ?? []).map((cid) => `${g.name}: ${g.choices.find((c) => c.id === cid)?.name}`));
    if (onAdd) {
      onAdd(withAllergies([{ item_id: item.id, quantity, selections, notes: notes.trim() || null }], allergies?.value ?? "")[0]!);
      onClose();
      return;
    }
    // One cart holds items from every shop: this joins whatever is already in it.
    add(restaurantId, restaurantName, {
      key: cartKey(restaurantId, item.id, selections, notes.trim() || undefined), item_id: item.id, name: item.name, unit_price_kobo: unit,
      quantity, selections, selection_labels: labels, notes: notes.trim() || undefined,
    });
    onClose();
    if (goToCart) router.push("/cart");
  }

  return (
    <Dialog open onClose={onClose} title={item.name} footer={
      // On a phone the button gets a row of its own, or its price would stick out of the window.
      <div className="flex flex-wrap items-center justify-center gap-3">
        <Stepper name={item.name} value={quantity} max={Math.min(AT_ONCE, room)} onChange={setWanted} />
        <Button size="lg" className="flex-1 basis-52" onClick={addToCart} disabled={Boolean(error)}>
          {onAdd ? "Add" : "Add to cart"} · {formatNaira(unit * quantity)}
        </Button>
      </div>
    }>
      <div className="space-y-5">
        {(item.brand || item.unit_label) && (
          <p className="text-sm font-semibold">{[item.brand, item.unit_label].filter(Boolean).join(" · ")}</p>
        )}
        {left !== null && item.is_available && <p className="text-sm font-semibold text-warning">Only {left} left</p>}
        {item.description && <p className="text-sm text-muted">{item.description}</p>}
        {item.allergens.length > 0 && <p className="text-xs text-muted">Contains: {item.allergens.join(", ")}</p>}
        {itemGroups.map((g) => (
          <fieldset key={g.id} className="min-w-0 space-y-2">
            <legend className="flex w-full items-center justify-between text-sm font-semibold">
              {g.name}
              <span className="text-xs font-normal text-muted">
                {g.min_select > 0 ? "Required" : "Optional"}{g.max_select > 1 ? ` · up to ${g.max_select}` : ""}
              </span>
            </legend>
            {g.choices.map((c) => {
              const checked = (chosen[g.id] ?? []).includes(c.id);
              return (
                <label key={c.id} className={cn("flex min-h-11 cursor-pointer items-center justify-between gap-3 rounded-md border px-3 py-2.5 text-sm",
                  checked ? "border-primary bg-primary-soft" : "border-border", !c.is_available && "cursor-not-allowed opacity-60")}>
                  <span className="flex items-center gap-2">
                    {/* A radio button cannot be switched off again, so only a choice that must be made is one. What has
                        sold out since it was chosen can still be taken off. */}
                    <input type={g.max_select === 1 && g.min_select > 0 ? "radio" : "checkbox"} name={g.id} checked={checked}
                      disabled={!c.is_available && !checked}
                      onChange={() => toggle(g, c.id)} className="accent-[var(--gm-primary)]" />
                    {c.name}
                  </span>
                  {c.is_available ? c.price_delta_kobo > 0 && <span className="text-muted">+{formatNaira(c.price_delta_kobo)}</span> : <span className="font-semibold">Sold out</span>}
                </label>
              );
            })}
          </fieldset>
        ))}
        {allergies && (
          <Field label="Any allergies? (optional)" htmlFor="item-allergies" hint="The shop gets a warning with it. Your group sees it too.">
            <Input id="item-allergies" value={allergies.value} maxLength={ALLERGIES_MAX} onChange={(e) => allergies.onChange(e.target.value)}
              placeholder="e.g. peanuts, shellfish" />
          </Field>
        )}
        <label className="block space-y-1.5 text-sm font-semibold">
          Notes for {notesFor} (optional)
          <Textarea value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={200} placeholder={notesHint} />
        </label>
        {error && <p role="status" className="text-sm text-muted">{error}</p>}
      </div>
    </Dialog>
  );
}
