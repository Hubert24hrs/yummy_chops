"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { formatNaira, nairaToKobo, newIdempotencyKey, type MenuItem, type OptionGroup } from "@gudmeal/api-client";
import { Button, Field, Input } from "@gudmeal/ui";
import { useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { useFieldArray, useForm, useWatch } from "react-hook-form";
import { z } from "zod";
import { Dialog } from "@/components/dialog";
import { useAction } from "@/lib/action";
import { useApi } from "@/lib/api";
import { howMany, type shopWords } from "@/lib/words";
import { Availability } from "./availability";

/** What customers choose with an item: a size, a side, extras. Items share a group; the item's form says which ones it has.
 * `edits`: this person may change the groups, not only say what is sold out. */
export function Options({ rid, groups, items, words, edits }: {
  rid: string; groups: OptionGroup[]; items: MenuItem[]; words: ReturnType<typeof shopWords>; edits: boolean;
}) {
  const api = useApi();
  const [editing, setEditing] = useState<OptionGroup | "new" | null>(null);
  return (
    <section className="space-y-2" aria-label="Options">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-sm font-semibold uppercase tracking-wide text-muted">Options · {groups.length}</h3>
          <p className="text-sm text-muted">What customers choose with {words.shop ? "a product" : "an item"}, like a size or extras.</p>
        </div>
        {edits && <Button variant="outline" className="min-h-11" onClick={() => setEditing("new")}><Plus className="size-4" aria-hidden="true" /> Add options</Button>}
      </div>
      {groups.length > 0 && (
        <div className="divide-y divide-border rounded-lg border border-border bg-surface">
          {groups.map((group) => {
            const users = items.filter((i) => i.option_group_ids.includes(group.id)).map((i) => i.name);
            return (
              <div key={group.id} className="space-y-2 p-3">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="break-words font-semibold">{group.name}</p>
                    <p className="break-words text-sm text-muted">Customers {howMany(group)}. {users.length ? `Used by ${users.join(", ")}.` : "Nothing uses it yet."}</p>
                  </div>
                  {edits && <Button variant="ghost" className="min-h-11" onClick={() => setEditing(group)} aria-label={`Edit ${group.name}`}><Pencil className="size-4" aria-hidden="true" /></Button>}
                </div>
                <ul className="space-y-2">
                  {group.choices.map((choice) => (
                    <li key={choice.id} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-sm">
                      <span className="min-w-0 break-words">{choice.name}{choice.price_delta_kobo > 0 && <span className="text-muted"> +{formatNaira(choice.price_delta_kobo)}</span>}</span>
                      <Availability rid={rid} name={`${group.name}, ${choice.name}`} words={words} of={choice}
                        save={(available, until) => api.partner.setChoiceAvailability(rid, group.id, choice.id, available, until)} />
                    </li>
                  ))}
                </ul>
              </div>
            );
          })}
        </div>
      )}
      {editing && <GroupEditor rid={rid} group={editing === "new" ? null : editing} words={words} onClose={() => setEditing(null)} />}
    </section>
  );
}

const HOW_MANY = "Use a whole number from 0 to 20";
const groupSchema = z.object({
  name: z.string().trim().min(1, "Enter a name").max(60, "Keep the name under 60 characters"),
  min_select: z.coerce.number().int(HOW_MANY).min(0, HOW_MANY).max(20, HOW_MANY),
  max_select: z.coerce.number().int(HOW_MANY).min(1, "At least 1").max(20, HOW_MANY),
  choices: z.array(z.object({
    id: z.string(),
    name: z.string().trim().min(1, "Enter a name").max(60, "Keep the name under 60 characters"),
    price_naira: z.coerce.number().min(0, "0 or more").max(1_000_000, "That price looks too high"),
  })),
}).refine((g) => g.max_select >= g.min_select, { path: ["max_select"], message: "Not fewer than they must choose" })
  .refine((g) => g.choices.length >= g.min_select, { path: ["min_select"], message: "There are not that many choices" });
type GroupValues = z.input<typeof groupSchema>;
const newChoice = () => ({ id: newIdempotencyKey("c"), name: "", price_naira: "" }); // without a price it costs nothing more

function GroupEditor({ rid, group, words, onClose }: {
  rid: string; group: OptionGroup | null; words: ReturnType<typeof shopWords>; onClose: () => void;
}) {
  const api = useApi();
  const qc = useQueryClient();
  const { register, handleSubmit, control, formState: { errors } } = useForm<GroupValues, unknown, z.output<typeof groupSchema>>({
    resolver: zodResolver(groupSchema),
    defaultValues: group ? {
      name: group.name, min_select: group.min_select, max_select: group.max_select,
      choices: group.choices.map((c) => ({ id: c.id, name: c.name, price_naira: c.price_delta_kobo / 100 })),
    } : { name: "", min_select: 1, max_select: 1, choices: [newChoice(), newChoice()] },
  });
  const choices = useFieldArray({ control, name: "choices", keyName: "key" });
  const [min, max] = useWatch({ control, name: ["min_select", "max_select"] }).map(Number) as [number, number];
  const save = useAction({
    mutationFn: async ({ choices: wanted, ...rest }: z.output<typeof groupSchema>) => {
      // The group is saved as a whole. What ran out or came back while this form was open is not the form's business.
      const now = group && (await api.partner.menu(rid)).option_groups.find((g) => g.id === group.id);
      const body = {
        ...rest,
        choices: wanted.map(({ id, name, price_naira }) => {
          const { is_available = true, sold_out_until = null } = now?.choices.find((c) => c.id === id) ?? {};
          return { id, name, price_delta_kobo: nairaToKobo(price_naira), is_available, sold_out_until };
        }),
      };
      return group ? api.partner.updateOptionGroup(rid, group.id, body) : api.partner.createOptionGroup(rid, body);
    },
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ["menu", rid] }); onClose(); },
  });
  return (
    <Dialog onClose={onClose} title={group ? `Edit ${group.name}` : "New options"} footer={
      <div className="flex justify-end gap-2">
        <Button variant="ghost" className="min-h-11" onClick={onClose}>Cancel</Button>
        <Button className="min-h-11" onClick={handleSubmit((v) => save.run(v))} loading={save.isPending}>Save</Button>
      </div>
    }>
      <form className="space-y-4" onSubmit={(ev) => ev.preventDefault()}>
        <Field label="Name" htmlFor="gn" hint="What customers read above the choices, e.g. Choose a size" error={errors.name?.message}>
          <Input id="gn" {...register("name")} />
        </Field>
        <div className="grid grid-cols-2 gap-4">
          <Field label="They must choose" htmlFor="gmin" hint="0: they can leave it out" error={errors.min_select?.message}>
            <Input id="gmin" type="number" min={0} max={20} {...register("min_select")} />
          </Field>
          <Field label="They can choose up to" htmlFor="gmax" error={errors.max_select?.message}>
            <Input id="gmax" type="number" min={1} max={20} {...register("max_select")} />
          </Field>
        </div>
        {max >= min && max > 0 && <p className="text-sm text-muted">Customers {howMany({ min_select: min, max_select: max })}.</p>}
        <fieldset className="space-y-3">
          <legend className="text-sm font-semibold">Choices</legend>
          {choices.fields.map((choice, i) => (
            // On a phone the name has the first line for itself.
            <div key={choice.key} className="flex flex-wrap items-start gap-2">
              <div className="min-w-0 basis-full sm:flex-1 sm:basis-0">
                <Field label={`Choice ${i + 1}`} htmlFor={`cn${i}`} error={errors.choices?.[i]?.name?.message}><Input id={`cn${i}`} {...register(`choices.${i}.name`)} /></Field>
              </div>
              <div className="min-w-0 flex-1 sm:w-28 sm:flex-none">
                <Field label="Extra price (₦)" htmlFor={`cp${i}`} error={errors.choices?.[i]?.price_naira?.message}>
                  <Input id={`cp${i}`} type="number" step="50" min="0" placeholder="0" aria-label={`Extra price (₦) of choice ${i + 1}`} {...register(`choices.${i}.price_naira`)} />
                </Field>
              </div>
              {choices.fields.length > 1 && (
                <Button variant="ghost" className="mt-6 min-h-11" onClick={() => choices.remove(i)} aria-label={`Remove choice ${i + 1}`}><Trash2 className="size-4" aria-hidden="true" /></Button>
              )}
            </div>
          ))}
          {choices.fields.length < 30 && (
            <Button variant="outline" className="min-h-11" onClick={() => choices.append(newChoice())}><Plus className="size-4" aria-hidden="true" /> Add a choice</Button>
          )}
        </fieldset>
        {!group && <p className="text-sm text-muted">After saving, open {words.shop ? "a product" : "an item"} and tick these options there.</p>}
        {save.error && <p role="alert" className="text-sm text-danger">{save.error.message}</p>}
      </form>
    </Dialog>
  );
}
