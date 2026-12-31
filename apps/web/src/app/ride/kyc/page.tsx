"use client";

import { ApiError, type RiderIdType, type RiderKyc } from "@gudmeal/api-client";
import { Button, Card, ErrorState, Skeleton, cn } from "@gudmeal/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BadgeCheck, CheckCircle2, Circle, CircleAlert, Hourglass } from "lucide-react";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { RequireSavedAccount } from "@/components/save-account";
import { useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { smallerPhoto } from "@/lib/photo";

// A rider's KYC on the website: one valid ID card, the same as in the Yummy Chops Rider app (ADR-0039).
/** The API takes photos up to 5 MB. */
const MAX_UPLOAD_BYTES = 5 * 1024 * 1024;

/** A photo of an ID, made smaller. One that the browser can't redraw is sent as it is (the API checks what it is), and its
 * size is checked before it is read: sending a big file only for the API to refuse it wastes the rider's time and data. */
const readForUpload = (file: File): Promise<string> => smallerPhoto(file).catch(() => new Promise<string>((resolve, reject) => {
  if (file.size > MAX_UPLOAD_BYTES) {
    reject(new Error("This photo is too large (at most 5 MB). Choose a smaller one."));
    return;
  }
  const reader = new FileReader();
  reader.onload = () => resolve(String(reader.result));
  reader.onerror = () => reject(new Error("The photo could not be read"));
  reader.readAsDataURL(file);
}));

export default function RiderKycPage() {
  return (
    <div className="container-page max-w-3xl space-y-6 py-8">
      <h1 className="font-display text-4xl">Your rider KYC</h1>
      <RequireSavedAccount note="Use the account you signed up to ride with."><KycForm /></RequireSavedAccount>
    </div>
  );
}

function KycForm() {
  const api = useApi();
  const { refreshToken } = useAuth();
  const qc = useQueryClient();
  const kyc = useQuery({
    queryKey: ["rider-kyc"],
    retry: false,
    queryFn: async () => {
      try {
        return await api.riderKyc.get();
      } catch (e) {
        // Signed up a moment ago (here or in the app): this browser's sign-in token may predate the rider role.
        if (e instanceof ApiError && e.status === 403) {
          await refreshToken();
          return api.riderKyc.get();
        }
        throw e;
      }
    },
  });
  if (kyc.error instanceof ApiError && kyc.error.status === 403) {
    return (
      <Card className="space-y-3 p-6">
        <p>This account is not a rider yet.</p>
        <Link href="/ride" className="inline-flex min-h-11 items-center font-semibold text-primary hover:underline">Sign up as a rider first</Link>
      </Card>
    );
  }
  if (!kyc.data) return kyc.error ? <ErrorState message={kyc.error.message} onRetry={() => kyc.refetch()} /> : <Skeleton className="h-96" />;
  const support = <Link href="/support/new" className="inline-flex min-h-11 items-center font-bold text-primary underline">Contact support</Link>;
  const { suspended } = kyc.data;
  return (
    <div className="space-y-6">
      {suspended && (
        <State icon={CircleAlert} tone="text-danger" title="Your rider account is suspended">
          <p className="text-sm">You can&apos;t take deliveries for now.</p>
          {support}
        </State>
      )}
      {!(suspended && kyc.data.status === "verified") && <StatusCard kyc={kyc.data} />}
      <IdCard kyc={kyc.data} onChange={(k) => qc.setQueryData(["rider-kyc"], k)} />
      {!suspended && <p className="text-sm text-muted">Any questions about your sign-up? {support}</p>}
    </div>
  );
}

/** The kind of ID and one photo of it, then Submit. Each step is saved as it is made; there is nothing to fill in while
 * the team checks the ID, or once the rider is verified. */
function IdCard({ kyc, onChange }: { kyc: RiderKyc; onChange: (k: RiderKyc) => void }) {
  const api = useApi();
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null);
  const says = (done: string) => ({
    onMutate: () => setMessage(null),
    onSuccess: (k: RiderKyc) => { onChange(k); setMessage({ text: done, error: false }); },
    onError: (e: Error) => setMessage({ text: e.message, error: true }),
  });
  const choose = useMutation({ mutationFn: (id_type: RiderIdType) => api.riderKyc.update({ id_type }), ...says("Saved.") });
  const upload = useMutation({ mutationFn: async (photo: File) => api.riderKyc.upload(await readForUpload(photo)), ...says("Photo uploaded.") });
  const submit = useMutation({ mutationFn: () => api.riderKyc.submit(), ...says("Submitted.") });
  const chosen = choose.isPending ? choose.variables : kyc.id_type;
  const { uploaded } = kyc.documents.id_card;

  return (
    <>
      {message && <p role={message.error ? "alert" : "status"} className={message.error ? "text-sm text-danger" : "text-sm text-muted"}>{message.text}</p>}
      {kyc.editable && (
        <>
          <Card className="space-y-5 p-6">
            <div className="space-y-1">
              <h2 className="font-display text-2xl">Your ID card</h2>
              <p className="text-sm text-muted">
                One valid ID is enough. The name on it must be the name you signed up with
                {kyc.full_name && <>: <strong className="text-text">{kyc.full_name}</strong></>}.
              </p>
            </div>
            <div role="radiogroup" aria-label="Kind of ID" className="grid gap-2 sm:grid-cols-2">
              {kyc.id_types.map((t) => (
                <button key={t.key} type="button" role="radio" aria-checked={chosen === t.key} disabled={choose.isPending} onClick={() => choose.mutate(t.key)}
                  className={cn("rounded-xl border-2 p-3 text-left font-semibold", chosen === t.key ? "border-primary bg-primary-soft" : "border-border hover:border-primary/40")}>
                  {t.label}
                </button>
              ))}
            </div>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                {uploaded ? <CheckCircle2 className="size-5 shrink-0 text-success" aria-hidden="true" /> : <Circle className="size-5 shrink-0 text-muted" aria-hidden="true" />}
                <div>
                  <p className="font-medium">A photo of your ID</p>
                  <p className="text-xs text-muted">{uploaded ? "Uploaded" : "In good light, with every word easy to read"}</p>
                </div>
              </div>
              <label className="inline-flex min-h-11 cursor-pointer items-center rounded-lg border border-border px-3 text-sm font-semibold focus-within:ring-2 focus-within:ring-primary hover:bg-surface-muted">
                {upload.isPending ? "Uploading…" : uploaded ? "Replace the photo" : "Take or choose a photo"}
                <input type="file" className="sr-only" aria-label="A photo of your ID" accept="image/*" disabled={upload.isPending}
                  onChange={(e) => { const photo = e.target.files?.[0]; if (photo) upload.mutate(photo); e.target.value = ""; }} />
              </label>
            </div>
          </Card>
          <Button className="min-h-11" onClick={() => submit.mutate()} loading={submit.isPending} disabled={kyc.missing.length > 0 || choose.isPending || upload.isPending}>
            Submit for checking
          </Button>
        </>
      )}
    </>
  );
}

/** What counts for them now. */
function State({ icon: Icon, tone, title, children }: { icon: typeof BadgeCheck; tone: string; title: string; children: ReactNode }) {
  return (
    <Card className="flex items-start gap-4 p-5" aria-live="polite">
      <Icon className={cn("size-8 shrink-0", tone)} aria-hidden="true" />
      <div>
        <h2 className="text-xl font-semibold">{title}</h2>
        {children}
      </div>
    </Card>
  );
}

function StatusCard({ kyc }: { kyc: RiderKyc }) {
  const missing = kyc.missing.length;
  const todo = missing ? `${missing === 1 ? "1 thing" : `${missing} things`} still to do: ${kyc.missing.join(", ")}.` : null;
  const [icon, title, body] = {
    verified: [BadgeCheck, "Verified", "You can go online in the Yummy Chops Rider app and take deliveries."],
    submitted: [Hourglass, "With the team for review", "We check your ID and let you know. No changes meanwhile."],
    needs_changes: [CircleAlert, "Please fix your KYC", kyc.review_note || "The team asked for a new photo of your ID."],
    rejected: [CircleAlert, "Not approved", kyc.review_note || "Your sign-up was not approved."],
    draft: [Circle, "Complete your KYC", todo ?? "All done: submit it for checking."],
  }[kyc.status] as [typeof BadgeCheck, string, string];
  return (
    <State icon={icon} tone={kyc.status === "verified" ? "text-success" : "text-primary"} title={title}>
      <p className="text-sm text-muted">{body}</p>
      {kyc.status === "needs_changes" && todo && <p className="text-sm text-muted">{todo}</p>}
    </State>
  );
}
