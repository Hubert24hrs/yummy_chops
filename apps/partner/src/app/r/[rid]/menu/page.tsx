"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { formatNaira, nairaToKobo, type MenuItem, type OptionGroup } from "@gudmeal/api-client";
import { Badge, Button, ErrorState, Field, Input, Select, Skeleton, Textarea } from "@gudmeal/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Camera, FileUp, Pencil, Plus, Trash2 } from "lucide-react";
import { use, useId, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Dialog } from "@/components/dialog";
import { useAction } from "@/lib/action";
import { useApi } from "@/lib/api";
import { has } from "@/lib/menu";
import { PHOTO_TYPES, shrinkPhoto } from "@/lib/photo";
import { may, useMyShops } from "@/lib/shops";
import { KINDS, howMany, shopWords } from "@/lib/words";
import { Availability } from "./availability";
import { ImportDialog } from "./import-dialog";
import { Options } from "./options";

const MOST_LETTERS = 400;
const csv = (s: string) => s.split(",").map((x) => x.trim().toLowerCase()).filter(Boolean);
/** Words with commas between them, as many as the server takes. */
const list = (most: number, tooMany: string) => z.string().refine((s) => csv(s).length <= most, tooMany);
const itemSchema = z.object({
  name: z.string().trim().min(2, "Enter the name").max(80, "Keep the name under 80 characters"),
  brand: z.string().trim().max(40, "Keep the brand under 40 characters"),
  unit_label: z.string().trim().max(30, "Keep the size under 30 characters"),
  emoji: z.string().trim().max(8, "One emoji is enough"),
  requires_prescription: z.boolean(),
  description: z.string().max(MOST_LETTERS, `Keep the description under ${MOST_LETTERS} characters`),
  price_naira: z.coerce.number().positive("Enter a price").max(1_000_000, "That price looks too high"),
  category_id: z.string().min(1, "Choose a category"),
  kind: z.enum(["main", "combo", "side", "snack", "drink", "dessert", "extra", "product"], "Choose a type"),
  serves: z.coerce.number().int("Use a whole number").min(1, "At least 1 person").max(20, "At most 20 people"),
  tags: list(15, "Use at most 15 tags"),
  allergens: list(15, "Give at most 15 allergens"),
  dietary: list(10, "Give at most 10 of these"),
});
type ItemValues = z.input<typeof itemSchema>;
/** From so many on, scrolling for one of them takes too long. */
const MANY = 11;

export default function MenuPage({ params }: { params: Promise<{ rid: string }> }) {
  const { rid } = use(params);
  const api = useApi();
  // Every order takes from the numbers left, also while this page stays open.
  const menu = useQuery({ queryKey: ["menu", rid], queryFn: () => api.partner.menu(rid), refetchInterval: 120_000 });
  const mine = useMyShops().data ?? [];
  /** Everybody says here what is sold out and how many are left. What is for sale, and its price, is not for the whole kitchen. */
  const edits = may(mine.find((m) => m.restaurant.id === rid)?.role, "menu");
  const [editing, setEditing] = useState<MenuItem | "new" | null>(null);
  const [importing, setImporting] = useState(false);
  const [search, setSearch] = useState("");

  if (menu.isLoading) return <Skeleton className="h-96" />;
  // Only while there is nothing to show: what somebody is typing stays when the page can't be read again.
  if (!menu.data) return <ErrorState message={menu.error?.message ?? "Unavailable"} onRetry={() => menu.refetch()} />;
  const { restaurant, categories, items, option_groups: groups } = menu.data;
  const words = shopWords(restaurant.vertical);
  const { business_id } = restaurant;
  const branches = Boolean(business_id) && mine.filter((m) => m.restaurant.business_id === business_id).length > 1;
  const looksFor = search.trim();
  const found = items.filter((i) => has(i, looksFor));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="font-display text-2xl">{words.title}</h2>
        {edits && (
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" className="min-h-11" onClick={() => setImporting(true)}><FileUp className="size-4" aria-hidden="true" /> Import from spreadsheet</Button>
            <Button className="min-h-11" onClick={() => setEditing("new")}><Plus className="size-4" aria-hidden="true" /> {words.add}</Button>
          </div>
        )}
      </div>
      <p className="max-w-2xl text-sm text-muted">
        <strong className="font-semibold">Number left</strong> goes down by itself with every order. At 0 customers can&apos;t order it any more. Leave it empty if you don&apos;t count.
        {branches && " Your branches sell from the same list, so a number counts for all of them together."}
      </p>
      {(items.length >= MANY || search) && (
        <Input type="search" className="max-w-md" aria-label={`Search your ${words.list}`} placeholder={`Search your ${words.list}`} value={search} onChange={(e) => setSearch(e.target.value)} />
      )}
      {looksFor && <p role="status" className="text-sm text-muted">{found.length ? `${found.length} found` : `Nothing on your ${words.list} has that name.`}</p>}
      {categories.map((cat) => {
        const list = found.filter((i) => i.category_id === cat.id);
        return (!looksFor || list.length > 0) && (
          <section key={cat.id} className="space-y-2">
            <h3 className="text-sm font-semibold uppercase tracking-wide text-muted">{cat.name} · {list.length}</h3>
            <div className="divide-y divide-border rounded-lg border border-border bg-surface">
              {list.map((item) => <ItemRow key={item.id} rid={rid} item={item} words={words} onEdit={edits ? () => setEditing(item) : undefined} />)}
              {list.length === 0 && <p className="p-4 text-sm text-muted">{words.empty}</p>}
            </div>
          </section>
        );
      })}
      <Options rid={rid} groups={groups} items={items} words={words} edits={edits} />
      {importing && <ImportDialog rid={rid} shop={words.shop} onClose={() => setImporting(false)} />}
      {editing && <ItemEditor rid={rid} words={words} branches={branches} item={editing === "new" ? null : editing} categories={categories} groups={groups} onClose={() => setEditing(null)} />}
    </div>
  );
}

function ItemRow({ rid, item, words, onEdit }: { rid: string; item: MenuItem; words: ReturnType<typeof shopWords>; onEdit?: () => void }) {
  const api = useApi();
  return (
    <div className="flex flex-wrap items-center gap-3 p-3">
      <span className="grid size-12 shrink-0 place-items-center overflow-hidden rounded-md bg-surface-muted text-2xl" aria-hidden="true">
        {item.image_url
          // eslint-disable-next-line @next/next/no-img-element
          ? <img src={item.image_url} alt="" className="size-full object-cover" />
          : (item.emoji ?? "🍽️")}
      </span>
      <div className="min-w-0 flex-1 basis-40">
        <p className="break-words font-semibold">
          {item.emoji ? `${item.emoji} ` : ""}{item.name} {item.option_group_ids.length > 0 && <Badge>Options</Badge>}
          {item.requires_prescription && <Badge tone="danger">Prescription only · hidden from customers</Badge>}
        </p>
        <p className="text-sm text-muted">
          {formatNaira(item.price_kobo)}{[item.brand, item.unit_label].filter(Boolean).map((x) => ` · ${x}`).join("")}
          {item.serves > 1 ? ` · serves ${item.serves}` : ""}
        </p>
      </div>
      <NumberLeft rid={rid} item={item} />
      <Availability rid={rid} name={item.name} words={words} of={item}
        save={(available, until) => api.partner.setAvailability(rid, item.id, available, until)} />
      {onEdit && <Button variant="ghost" className="min-h-11" onClick={onEdit} aria-label={`Edit ${item.name}`}><Pencil className="size-4" aria-hidden="true" /></Button>}
    </div>
  );
}

/** For shops that count. Only a number that somebody changed is saved: saving one also puts the item back on sale. */
function NumberLeft({ rid, item }: { rid: string; item: MenuItem }) {
  const api = useApi();
  const qc = useQueryClient();
  const id = useId();
  const [typed, setTyped] = useState<string | null>(null);
  const counted = item.stock_left ?? null;
  const value = typed ?? String(counted ?? "");
  const left = value === "" ? null : Number(value);
  const save = useAction({
    mutationFn: () => api.partner.setStock(rid, item.id, left),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["menu", rid] });
      setTyped(null);
    },
  });
  return (
    <form className="flex flex-wrap items-center gap-2 text-sm" onSubmit={(e) => { e.preventDefault(); if (left !== counted) save.run(); }}>
      <label htmlFor={id}>Number left</label>
      <span className="w-24"><Input id={id} type="number" inputMode="numeric" min={0} max={100_000} step={1} aria-label={`Number left: ${item.name}`}
        value={value} disabled={save.isPending} onChange={(e) => setTyped(e.target.value)} /></span>
      {left !== counted && <Button type="submit" variant="outline" className="min-h-11" loading={save.isPending} aria-label={`Save the number left: ${item.name}`}>Save</Button>}
      {save.error && <p role="alert" className="basis-full text-danger">{save.error.message}</p>}
    </form>
  );
}

function ItemEditor({ rid, words, branches, item, categories, groups, onClose }: {
  rid: string; words: ReturnType<typeof shopWords>; branches: boolean; item: MenuItem | null; categories: { id: string; name: string }[]; groups: OptionGroup[];
  onClose: () => void;
}) {
  const api = useApi();
  const qc = useQueryClient();
  const [optionIds, setOptionIds] = useState(item?.option_group_ids ?? []);
  const { register, handleSubmit, formState } = useForm<ItemValues>({
    resolver: zodResolver(itemSchema),
    defaultValues: item ? {
      name: item.name, description: item.description, price_naira: item.price_kobo / 100, category_id: item.category_id,
      kind: item.kind, serves: item.serves, tags: item.tags.join(", "), allergens: item.allergens.join(", "),
      dietary: item.dietary.join(", ").replaceAll("_", " "),
      brand: item.brand ?? "", unit_label: item.unit_label ?? "", emoji: item.emoji ?? "", requires_prescription: item.requires_prescription ?? false,
    } : {
      name: "", description: "", price_naira: "", category_id: categories[0]?.id ?? "", kind: words.shop ? "product" : "main", serves: 1,
      tags: "", allergens: "", dietary: "", brand: "", unit_label: "", emoji: "", requires_prescription: false,
    },
  });
  const save = useAction({
    mutationFn: (v: z.output<typeof itemSchema>) => {
      const body = {
        name: v.name, description: v.description, price_kobo: nairaToKobo(v.price_naira), category_id: v.category_id, kind: v.kind,
        serves: v.serves, tags: csv(v.tags), allergens: csv(v.allergens), option_group_ids: optionIds,
        dietary: csv(v.dietary).map((d) => d.replace(/[\s-]+/g, "_")), spice_level: item?.spice_level ?? 0,
        brand: v.brand || null, unit_label: v.unit_label || null, emoji: v.emoji || null,
        requires_prescription: words.pharmacy && v.requires_prescription,
        // Not on this form: sent back as they are, or saving would wipe the item's prep time and place in the list.
        // The photo, whether it is sold out and how many are left are not sent: they are saved at once when they change,
        // also while this form is open, and the server keeps what a request leaves out.
        prep_minutes: item?.prep_minutes ?? null, position: item?.position ?? 0,
      };
      return item ? api.partner.updateItem(rid, item.id, body) : api.partner.createItem(rid, body);
    },
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ["menu", rid] }); onClose(); },
  });
  const e = formState.errors;
  return (
    <Dialog onClose={onClose} title={item ? `Edit ${item.name}` : words.newTitle} footer={
      <div className="flex justify-end gap-2">
        <Button variant="ghost" className="min-h-11" onClick={onClose}>Cancel</Button>
        <Button className="min-h-11" onClick={handleSubmit((v) => save.run(v as z.output<typeof itemSchema>))} loading={save.isPending}>Save</Button>
      </div>
    }>
      <form className="grid gap-4 sm:grid-cols-2" onSubmit={(ev) => ev.preventDefault()}>
        <div className="sm:col-span-2">
          {item ? <PhotoPicker rid={rid} item={item} /> : <p className="text-sm text-muted">Save the {words.shop ? "product" : "item"} first, then add its photo.</p>}
        </div>
        <Field label="Name" htmlFor="n" error={e.name?.message}><Input id="n" {...register("name")} /></Field>
        <Field label="Price (₦)" htmlFor="p" error={e.price_naira?.message}><Input id="p" type="number" step="50" min="0" {...register("price_naira")} /></Field>
        {words.shop && (
          <>
            <Field label="Brand" htmlFor="b" hint="Leave empty for unbranded products" error={e.brand?.message}><Input id="b" {...register("brand")} /></Field>
            <Field label="Size or measure" htmlFor="u" hint={words.unitHint} error={e.unit_label?.message}><Input id="u" {...register("unit_label")} /></Field>
          </>
        )}
        <div className="sm:col-span-2"><Field label="Description" htmlFor="d" hint={`At most ${MOST_LETTERS} letters`} error={e.description?.message}><Textarea id="d" maxLength={MOST_LETTERS} {...register("description")} /></Field></div>
        <Field label="Category" htmlFor="c" error={e.category_id?.message}><Select id="c" {...register("category_id")}>{categories.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select></Field>
        <Field label="Type" htmlFor="k" hint={words.kindHint} error={e.kind?.message}>
          <Select id="k" {...register("kind")}>{words.kinds.map((k) => <option key={k} value={k}>{KINDS[k]}</option>)}</Select>
        </Field>
        {words.shop ? (
          <Field label="Picture" htmlFor="em" hint="One emoji, shown until you add a photo" error={e.emoji?.message}><Input id="em" {...register("emoji")} /></Field>
        ) : (
          <Field label="Serves" htmlFor="s" error={e.serves?.message}><Input id="s" type="number" min={1} max={20} {...register("serves")} /></Field>
        )}
        <Field label="Tags" htmlFor="t" hint="Words that people search for, with commas between them" error={e.tags?.message}><Input id="t" {...register("tags")} /></Field>
        <Field label="Allergens" htmlFor="a" hint="What it contains, e.g. peanuts, shellfish, gluten" error={e.allergens?.message}><Input id="a" {...register("allergens")} /></Field>
        <Field label="Suitable for" htmlFor="sf" hint="e.g. halal, vegetarian, vegan, gluten free" error={e.dietary?.message}><Input id="sf" {...register("dietary")} /></Field>
        {groups.length > 0 && (
          <fieldset className="sm:col-span-2">
            <legend className="text-sm font-semibold">Options that customers choose from</legend>
            {groups.map((g) => (
              <label key={g.id} className="flex min-h-11 items-center gap-2 text-sm">
                <input type="checkbox" className="size-5 shrink-0 accent-primary" checked={optionIds.includes(g.id)}
                  onChange={(ev) => setOptionIds((ids) => (ev.target.checked ? [...ids, g.id] : ids.filter((id) => id !== g.id)))} />
                <span className="min-w-0 break-words">{g.name} <span className="text-muted">({howMany(g)})</span></span>
              </label>
            ))}
          </fieldset>
        )}
        {words.pharmacy && (
          <label className="flex items-start gap-2 text-sm sm:col-span-2">
            <input type="checkbox" className="mt-1" {...register("requires_prescription")} />
            <span>
              <span className="font-semibold">Needs a prescription</span>
              <span className="block text-muted">Yummy Chops delivers over-the-counter products only. A prescription-only product stays on your list but customers cannot see or order it.</span>
            </span>
          </label>
        )}
        {save.error && <p role="alert" className="text-sm text-danger sm:col-span-2">{save.error.message}</p>}
        {item && <div className="border-t border-border pt-4 sm:col-span-2"><RemoveItem rid={rid} item={item} words={words} branches={branches} onRemoved={onClose} /></div>}
      </form>
    </Dialog>
  );
}

/** Takes something off the menu for good, after a second question. What ran out is only set to sold out. */
function RemoveItem({ rid, item, words, branches, onRemoved }: {
  rid: string; item: MenuItem; words: ReturnType<typeof shopWords>; branches: boolean; onRemoved: () => void;
}) {
  const api = useApi();
  const qc = useQueryClient();
  const [asking, setAsking] = useState(false);
  const remove = useAction({
    mutationFn: () => api.partner.deleteItem(rid, item.id),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ["menu", rid] }); onRemoved(); },
  });
  if (!asking) {
    return <Button variant="ghost" className="min-h-11 text-danger!" onClick={() => setAsking(true)}><Trash2 className="size-4" aria-hidden="true" /> Remove from your {words.list}</Button>;
  }
  return (
    <div className="space-y-2 text-sm">
      <p className="break-words font-semibold" id="remove">
        Remove {item.name} from your {words.list}? Orders that have it stay as they are.{branches && " Your other branches don't sell it any more either."}
      </p>
      <div className="flex flex-wrap gap-2">
        <Button variant="danger" className="min-h-11" aria-describedby="remove" loading={remove.isPending} onClick={() => remove.run()}>Remove it</Button>
        <Button variant="outline" className="min-h-11" aria-describedby="remove" autoFocus disabled={remove.isPending} onClick={() => setAsking(false)}>Keep it</Button>
      </div>
      {remove.error && <p role="alert" className="text-danger">{remove.error.message}</p>}
    </div>
  );
}

/** The item's photo: shown, replaced or taken off at once (no need to press Save). */
function PhotoPicker({ rid, item }: { rid: string; item: MenuItem }) {
  const api = useApi();
  const qc = useQueryClient();
  const [url, setUrl] = useState(item.image_url);
  /** With a file the new photo; without one it goes away. */
  const save = useAction({
    mutationFn: async (file: File | null) => (file ? api.partner.setItemPhoto(rid, item.id, await shrinkPhoto(file)) : api.partner.removeItemPhoto(rid, item.id)),
    onSuccess: (saved) => { setUrl(saved.image_url); void qc.invalidateQueries({ queryKey: ["menu", rid] }); },
  });
  const uploading = save.isPending && !!save.variables;
  return (
    <div className="flex flex-wrap items-center gap-3">
      <span className="grid size-20 place-items-center overflow-hidden rounded-lg bg-surface-muted text-3xl">
        {url
          // eslint-disable-next-line @next/next/no-img-element
          ? <img src={url} alt={`Photo of ${item.name}`} className="size-full object-cover" />
          : <span aria-hidden="true">{item.emoji ?? "🍽️"}</span>}
      </span>
      <div className="space-y-1">
        <div className="flex flex-wrap gap-2">
          <label className="inline-flex min-h-11 cursor-pointer items-center gap-2 rounded-lg border border-border px-3 text-sm font-semibold hover:bg-surface-muted has-focus-visible:ring-2 has-focus-visible:ring-primary">
            <Camera className="size-4" aria-hidden="true" /> {uploading ? "Uploading…" : url ? "Change photo" : "Add photo"}
            <input type="file" accept={PHOTO_TYPES.join(",")} className="sr-only" aria-label={url ? "Change photo" : "Add photo"}
              disabled={save.isPending}
              onChange={(e) => { const f = e.target.files?.[0]; if (f) save.run(f); e.target.value = ""; }} />
          </label>
          {url && (
            <Button variant="ghost" className="min-h-11" onClick={() => save.run(null)} loading={save.isPending && !uploading} disabled={uploading}>
              <Trash2 className="size-4" aria-hidden="true" /> Remove photo
            </Button>
          )}
        </div>
        <p className="text-xs text-muted">A clear photo of the real {item.kind === "product" ? "product" : "dish"} on a plain background. JPEG, PNG or WebP.</p>
        {save.error && <p role="alert" className="text-sm text-danger">{save.error.message}</p>}
      </div>
    </div>
  );
}
