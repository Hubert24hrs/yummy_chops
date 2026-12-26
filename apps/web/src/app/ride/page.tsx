"use client";

import { ApiError, type Application } from "@gudmeal/api-client";
import { zodResolver } from "@hookform/resolvers/zod";
import { Button, Card, Field, Input, Select } from "@gudmeal/ui";
import { useMutation } from "@tanstack/react-query";
import { CheckCircle2 } from "lucide-react";
import Link from "next/link";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { RequireSavedAccount } from "@/components/save-account";
import { useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";

// Rider sign-up. The KYC follows, on the website or in the Yummy Chops Rider app: one valid ID card (ADR-0039).
const schema = z.object({
  full_name: z.string().trim().min(2, "Enter your full name").max(80),
  phone: z.string().trim().min(7, "Enter your WhatsApp number").max(20),
  email: z.string().trim().email("Enter a valid email address").max(120),
  residential_address: z.string().trim().min(5, "Enter where you live").max(200),
  vehicle: z.enum(["motorcycle", "bicycle", "car"]),
  city: z.enum(["Lagos", "Enugu"]),
});
type Values = z.infer<typeof schema>;

const underReview = (a: Application) => a.type === "rider" && (a.status === "submitted" || a.status === "in_review");
const refused = (e: unknown) => e instanceof ApiError && e.status === 409;

export default function RidePage() {
  return (
    <div className="container-page grid gap-10 py-10 lg:grid-cols-2">
      <div className="space-y-5">
        <h1 className="font-display text-4xl">Become our rider</h1>
        <p className="text-muted">Flexible hours, clear earnings for every delivery, and withdrawals to your bank.</p>
        <ol className="space-y-3 text-sm">
          <li><strong>1. Sign up</strong> here.</li>
          <li>
            <strong>2. Complete your KYC</strong> in the Yummy Chops Rider app or <Link href="/ride/kyc" className="font-semibold text-primary hover:underline">here on the website</Link>, signed in with the same account: a
            photo of one valid ID card. That can be your National ID card or NIN slip, driver&apos;s licence,
            voter&apos;s card or international passport.
          </li>
          <li>
            <strong>3. We check your ID</strong> and you get the <strong>Verified</strong> badge. Then go online and
            start delivering.
          </li>
        </ol>
      </div>
      <RequireSavedAccount note="Your account becomes your Yummy Chops Rider login, so save it with Google or email before you sign up.">
        <RiderForm />
      </RequireSavedAccount>
    </div>
  );
}

function RiderForm() {
  const api = useApi();
  const { user, refreshToken } = useAuth();
  const { register, handleSubmit, formState } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { vehicle: "motorcycle", city: "Lagos", email: user?.email ?? "", full_name: user?.displayName ?? "" },
  });
  const submit = useMutation({
    mutationFn: async (v: Values) => {
      try {
        await api.applications.rider(v);
      } catch (e) {
        // An earlier try may have got through and only its answer was lost: then the sign-up is there, and the KYC is next.
        // Somebody who rides already, or whose rider account is suspended, is refused as well and reads why.
        if (!refused(e) || !(await api.applications.mine()).some(underReview)) throw e;
      }
      await refreshToken(); // the account is now a rider: its sign-in token must say so for the KYC
    },
  });
  if (submit.isSuccess) {
    return (
      <Card className="space-y-4 p-8 text-center">
        <CheckCircle2 className="mx-auto size-12 text-secondary" />
        <h2 className="font-display text-2xl">You&apos;re signed up</h2>
        <p className="text-sm text-muted">
          Next, your KYC: complete it here, or in the <strong>Yummy Chops Rider</strong> app signed in with this account.
          Send a photo of one valid ID card, and we check it.
        </p>
        <Link href="/ride/kyc" className="inline-flex items-center justify-center rounded-xl bg-primary px-5 py-3 font-semibold text-on-primary shadow-sm hover:bg-primary-strong">
          Complete your KYC
        </Link>
      </Card>
    );
  }
  const e = formState.errors;
  return (
    <Card className="p-6">
      <form onSubmit={handleSubmit((v) => submit.mutate(v))} className="grid gap-4" noValidate>
        <Field label="Full name" htmlFor="fn" hint="As it stands on your ID card" error={e.full_name?.message}>
          <Input id="fn" autoComplete="name" {...register("full_name")} />
        </Field>
        <Field label="WhatsApp phone number" htmlFor="ph" error={e.phone?.message}>
          <Input id="ph" inputMode="tel" autoComplete="tel" placeholder="+234 803 000 0000" {...register("phone")} />
        </Field>
        <Field label="Email" htmlFor="em" error={e.email?.message}>
          <Input id="em" type="email" autoComplete="email" {...register("email")} />
        </Field>
        <Field label="Residential address" htmlFor="ra" error={e.residential_address?.message}>
          <Input id="ra" autoComplete="street-address" {...register("residential_address")} />
        </Field>
        <Field label="Vehicle" htmlFor="vh">
          <Select id="vh" {...register("vehicle")}>
            <option value="motorcycle">Motorcycle</option>
            <option value="bicycle">Bicycle</option>
            <option value="car">Car</option>
          </Select>
        </Field>
        <Field label="City you will ride in" htmlFor="ct">
          <Select id="ct" {...register("city")}>
            <option value="Lagos">Lagos</option>
            <option value="Enugu">Enugu</option>
          </Select>
        </Field>
        {submit.error && (
          <div className="text-sm">
            <p role="alert" className="text-danger">{submit.error.message}</p>
            {refused(submit.error) && (
              <Link href="/support/new" className="inline-flex min-h-11 items-center font-bold text-primary underline">Contact support</Link>
            )}
          </div>
        )}
        <Button type="submit" size="lg" loading={submit.isPending}>Sign up as a rider</Button>
      </form>
    </Card>
  );
}
