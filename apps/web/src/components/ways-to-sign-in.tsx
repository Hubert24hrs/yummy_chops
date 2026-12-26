"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Button, Card, Field, Input } from "@gudmeal/ui";
import { useState, type ReactNode } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { addWayMessage, useAuth, type SignInWay } from "@/lib/auth";
import { useAction } from "@/lib/order-actions";
import { asWritten, PhoneSignIn } from "./phone-sign-in";

/** How somebody can sign in to their account, and what they can add to it, as in the app: so nobody needs a second account. */
export function WaysToSignIn() {
  const { user, isGuest, addGoogle } = useAuth();
  const [open, setOpen] = useState<SignInWay | null>(null); // its fields are there to fill in
  const [added, setAdded] = useState<SignInWay | null>(null);
  const done = (way: SignInWay) => { setOpen(null); setAdded(way); };
  const google = useAction({ mutationFn: addGoogle, onSuccess: () => done("google.com") });
  if (!user || isGuest) return null; // a guest is asked to save the account
  const has = (way: string) => user.providerData.some((p) => p.providerId === way);
  /** A button that opens the fields for a way, and closes them again. */
  const add = (way: SignInWay, label: string) => (
    <Button variant="outline" size="sm" className="min-h-11" aria-expanded={open === way} disabled={google.isPending}
      onClick={() => { setAdded(null); google.reset(); setOpen(open === way ? null : way); }}>
      {open === way ? "Close" : label}
    </Button>
  );
  return (
    <Card className="p-5 text-sm">
      <h2 className="text-base font-semibold">How you can sign in</h2>
      <ul className="divide-y divide-border">
        <Way name="Email and password" which={has("password") ? user.email : null} added={added === "password"} button={add("password", "Add an email address")}>
          {open === "password" && <EmailForm onDone={() => done("password")} />}
        </Way>
        <Way name="Phone number" which={has("phone") ? asWritten(user.phoneNumber ?? "") : null} added={added === "phone"} button={add("phone", "Add your phone number")}>
          {open === "phone" && <PhoneSignIn adding onDone={() => done("phone")} />}
        </Way>
        <Way name="Google" which={has("google.com") ? "Connected" : null} added={added === "google.com"} button={(
          <Button variant="outline" size="sm" className="min-h-11" loading={google.isPending}
            onClick={() => { setAdded(null); setOpen(null); google.mutate(); }}>
            Connect Google
          </Button>
        )}>
          {google.error && <p role="alert" className="text-danger">{addWayMessage(google.error, "google.com")}</p>}
        </Way>
        {has("apple.com") && <Way name="Apple" which="Connected" />}
      </ul>
    </Card>
  );
}

/** One way: which one they have, or a button to add it, with what it opens. */
function Way({ name, which, added, button, children }: {
  name: string; which: string | null; added?: boolean; button?: ReactNode; children?: ReactNode;
}) {
  return (
    <li className="space-y-3 py-3">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <span className="font-medium">{name}</span>
        {which === null ? button : <span className="min-w-0 break-words text-muted">{which}</span>}
      </div>
      {added && <p role="status" className="text-secondary">Added. You can sign in with it from now on.</p>}
      {which === null && children}
    </li>
  );
}

const schema = z.object({ email: z.email("Enter a valid email"), password: z.string().min(6, "At least 6 characters") });
type Values = z.infer<typeof schema>;

function EmailForm({ onDone }: { onDone: () => void }) {
  const { addEmail } = useAuth();
  const { register, handleSubmit, formState: { errors } } = useForm<Values>({ resolver: zodResolver(schema) });
  const add = useAction<void, Values>({ mutationFn: ({ email, password }) => addEmail(email, password), onSuccess: onDone });
  return (
    <form className="space-y-4" noValidate onSubmit={handleSubmit((typed) => add.mutate(typed))}>
      <Field label="Email" htmlFor="email" error={errors.email?.message}>
        <Input id="email" type="email" autoComplete="email" autoFocus {...register("email")} />
      </Field>
      <Field label="Password" htmlFor="password" error={errors.password?.message}>
        <Input id="password" type="password" autoComplete="new-password" {...register("password")} />
      </Field>
      {add.error && <p role="alert" className="text-danger">{addWayMessage(add.error, "password")}</p>}
      <Button type="submit" block className="min-h-11" loading={add.isPending}>Add it</Button>
    </form>
  );
}
