"use client";

import { formatDateTime, type RiderKycReview } from "@gudmeal/api-client";
import { Badge, Button, Card, EmptyState, ErrorState, Select, Skeleton, Textarea } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useRef, useState } from "react";
import { Refused } from "@/components/dialog";
import { PrivateFile } from "@/components/private-file";
import { useApi } from "@/lib/api";
import { useCan } from "@/lib/can";
import { useReadAgain, useStep } from "@/lib/step";

/** The riders' ID cards, checked by hand by the team (ADR-0039): one valid card each. Verify the rider (the Verified badge; they
 * can then go online) or say what they must change. */
const STATUS_TONE: Record<string, "info" | "success" | "danger" | "progress"> = {
  submitted: "info", verified: "success", needs_changes: "progress", rejected: "danger", draft: "progress",
};
const STATUS_LABEL: Record<string, string> = {
  submitted: "Waiting for review", verified: "Verified", needs_changes: "Changes asked", rejected: "Turned down", draft: "Not submitted",
};

/** Where one stands who has nothing to check. */
const WAITS: Record<string, string> = {
  draft: "They have not sent their ID card yet. They do that in the rider app, or on our website.",
  needs_changes: "We asked them for a new photo. They have not sent it yet.",
  rejected: "We turned their sign-up down. They can sign up again, and then send a photo of their ID card.",
};

export default function RiderKycPage() {
  return <Suspense><RiderKyc /></Suspense>;
}

/** With `?rider=` it opens at one rider, however far they are: their own page, for example, leads there. */
function RiderKyc() {
  const rider = useSearchParams().get("rider");
  if (!rider) return <AllRiders />;
  return (
    <div tabIndex={-1} className="space-y-4 outline-none">
      <Link href="/rider-kyc" className="inline-flex min-h-11 items-center text-sm font-semibold text-primary-strong">All riders</Link>
      <h1 className="font-display text-3xl">Riders&apos; ID cards</h1>
      <Card className="max-w-2xl p-4"><KycReview uid={rider} /></Card>
    </div>
  );
}

function AllRiders() {
  const api = useApi();
  const [status, setStatus] = useState("submitted");
  const [open, setOpen] = useState<string | null>(null);
  const list = useQuery({ queryKey: ["rider-kyc", status], queryFn: () => api.admin.riderKyc(status || undefined) });
  return (
    <div tabIndex={-1} className="space-y-4 outline-none">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="font-display text-3xl">Riders&apos; ID cards</h1>
        <div className="w-52 max-w-full">
          <Select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status">
            <option value="submitted">Waiting for review</option>
            <option value="needs_changes">Changes asked</option>
            <option value="verified">Verified</option>
            <option value="draft">Not submitted yet</option>
            <option value="">All</option>
          </Select>
        </div>
      </div>
      <p className="text-sm text-muted">Each rider sends a photo of one valid ID card. Once you have verified them they can go online.</p>
      {list.isError && <ErrorState message={list.error.message} onRetry={() => list.refetch()} />}
      {list.isPending ? <Skeleton className="h-48" /> : list.data && (list.data.length === 0 ? (
        <EmptyState title="Nothing to review" body="A rider's ID card appears here when they submit it." />
      ) : (
        <div className="grid gap-3 lg:grid-cols-2">
          {list.data.map((k) => (
            <Card key={k.uid} className="space-y-2 p-4">
              <div className="flex items-center justify-between gap-2">
                <h2 className="font-semibold">{k.full_name || k.uid}</h2>
                <Badge tone={STATUS_TONE[k.status] ?? "info"}>{STATUS_LABEL[k.status] ?? k.status}</Badge>
              </div>
              <p className="text-sm text-muted">
                WhatsApp {k.whatsapp_phone || "—"}
                {k.id_label ? ` · ${k.id_label}` : ""}
                {(k.status === "draft" || k.status === "needs_changes") && k.missing > 0 ? ` · ${k.missing} still to do` : ""}
                {k.submitted_at ? ` · submitted ${formatDateTime(k.submitted_at)}` : ""}
              </p>
              <Button variant="outline" className="min-h-11" aria-label={`${open === k.uid ? "Close" : "Review"}: ${k.full_name || k.uid}`}
                onClick={() => { setOpen(open === k.uid ? null : k.uid); if (open === k.uid) void list.refetch(); }}>
                {open === k.uid ? "Close" : "Review"}
              </Button>
              {open === k.uid && <div className="border-t border-border pt-3"><KycReview uid={k.uid} onDone={() => setOpen(null)} /></div>}
            </Card>
          ))}
        </div>
      ))}
    </div>
  );
}

function KycReview({ uid, onDone }: { uid: string; onDone?: () => void }) {
  const api = useApi();
  const can = useCan();
  const readAgain = useReadAgain();
  const box = useRef<HTMLDivElement>(null);
  const detail = useQuery({ queryKey: ["rider-kyc", "detail", uid], queryFn: () => api.admin.riderKycDetail(uid) });
  const [note, setNote] = useState("");
  const decide = useStep((approve: boolean) => api.admin.decideRiderKyc(uid, { approve, note: note.trim() || undefined }), async () => {
    const page = box.current?.closest<HTMLElement>('[tabindex="-1"]');
    await readAgain();
    page?.focus(); // the button is gone now
    onDone?.();
  }, () => void detail.refetch()); // often a colleague was faster
  if (!detail.data) return detail.isFetching ? <Skeleton className="h-64" /> : <ErrorState message={detail.error?.message ?? "Not found"} onRetry={() => detail.refetch()} />;
  const k: RiderKycReview = detail.data;
  const card = k.documents.id_card;
  return (
    <div ref={box} className="space-y-4">
      {detail.isError && <ErrorState message={detail.error.message} onRetry={() => detail.refetch()} />}
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
        <dt className="text-muted">Name</dt><dd className="font-semibold">{k.full_name || "—"}</dd>
        <dt className="text-muted">Email</dt><dd>{k.email || "—"}</dd>
        <dt className="text-muted">Address</dt><dd>{k.residential_address || "—"}</dd>
        <dt className="text-muted">ID</dt><dd>{k.id_label ?? "—"}</dd>
      </dl>
      {can("riders:manage") && (
        <Link href={`/riders/${uid}`} className="inline-flex min-h-11 items-center text-sm font-semibold text-primary-strong">About {k.full_name || "this rider"}</Link>
      )}
      <div className="space-y-1">
        <h3 className="text-sm font-semibold">{card.label}</h3>
        {card.uploaded ? <KycFile uid={uid} kind="id_card" uploadedAt={card.uploaded_at} label={card.label} /> : <p className="text-sm text-muted">Not uploaded</p>}
      </div>
      {k.earlier_documents.length > 0 && (
        <div className="space-y-2">
          <h3 className="text-sm font-semibold">Sent before</h3>
          <div className="grid gap-3 sm:grid-cols-2">
            {k.earlier_documents.map((d) => (
              <figure key={d.kind} className="space-y-1">
                <figcaption className="text-sm">{d.label}</figcaption>
                <KycFile uid={uid} kind={d.kind} uploadedAt={d.uploaded_at} label={d.label} pdf={d.content_type === "application/pdf"} />
              </figure>
            ))}
          </div>
        </div>
      )}
      {k.review_note && <p className="text-sm text-muted">Last note: {k.review_note}</p>}
      {k.status === "submitted" ? (
        <>
          <div className="text-sm">
            <h3 className="font-semibold">Before you verify</h3>
            <ul className="list-disc pl-5">
              <li>The photo is clear.</li>
              <li>The name on the ID is the name above.</li>
              <li>The ID has not expired.</li>
            </ul>
          </div>
          <Textarea aria-label="Note to the rider" value={note} maxLength={500} disabled={decide.busy} onChange={(e) => setNote(e.target.value)}
            placeholder="What must the rider change? For example: the photo is blurred. They see this note." />
          <Refused error={decide.error} />
          <div className="flex flex-wrap gap-2">
            <Button className="min-h-11" onClick={() => decide.run(true)} loading={decide.busy} disabled={!card.uploaded}>Verify rider</Button>
            <Button variant="outline" className="min-h-11" onClick={() => decide.run(false)} disabled={!note.trim() || decide.busy}>Ask for a new photo</Button>
          </div>
        </>
      ) : (
        <div className="space-y-1 text-sm">
          {decide.error && <p role="status" className="rounded-md bg-accent-soft p-3">Somebody has decided about it meanwhile. This is how it stands now:</p>}
          <Badge tone={STATUS_TONE[k.status] ?? "info"}>{STATUS_LABEL[k.status] ?? k.status}</Badge>
          {WAITS[k.status] && <p>{WAITS[k.status]}</p>}
        </div>
      )}
    </div>
  );
}

/** A file of this rider. A new photo has a new upload time, so the one from before is never shown in its place. */
function KycFile({ uid, kind, uploadedAt, label, pdf }: { uid: string; kind: string; uploadedAt: string | null; label: string; pdf?: boolean }) {
  const api = useApi();
  return <PrivateFile id={["rider-kyc", uid, kind, uploadedAt]} load={() => api.admin.riderKycDocument(uid, kind)} label={label} pdf={pdf} />;
}
