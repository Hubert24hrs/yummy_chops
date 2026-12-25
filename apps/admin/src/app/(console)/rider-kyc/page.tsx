"use client";

import { formatDateTime, type RiderKycReview } from "@gudmeal/api-client";
import { Badge, Button, Card, EmptyState, ErrorState, Select, Skeleton, Textarea } from "@gudmeal/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useApi } from "@/lib/api";

/** Riders' KYC, checked by hand by the team (ADR-0039): one valid ID card. Verify the rider (the Verified badge; they
 * can then go online) or say what they must change. */
const STATUS_TONE: Record<string, "info" | "success" | "danger" | "progress"> = {
  submitted: "info", verified: "success", needs_changes: "progress", rejected: "danger", draft: "progress",
};
const STATUS_LABEL: Record<string, string> = {
  submitted: "Waiting for review", verified: "Verified", needs_changes: "Changes asked", rejected: "Turned down", draft: "Not submitted",
};

export default function RiderKycPage() {
  const api = useApi();
  const [status, setStatus] = useState("submitted");
  const [open, setOpen] = useState<string | null>(null);
  const list = useQuery({ queryKey: ["rider-kyc", status], queryFn: () => api.admin.riderKyc(status || undefined) });
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="font-display text-3xl">Rider KYC</h1>
        <Select value={status} onChange={(e) => setStatus(e.target.value)} className="w-52" aria-label="Status">
          <option value="submitted">Waiting for review</option>
          <option value="needs_changes">Changes asked</option>
          <option value="verified">Verified</option>
          <option value="draft">Not submitted yet</option>
          <option value="">All</option>
        </Select>
      </div>
      <p className="text-sm text-muted">Each rider sends a photo of one valid ID card. Once you have verified them they can go online.</p>
      {list.isLoading ? <Skeleton className="h-48" /> : list.error ? <ErrorState message={(list.error as Error).message} /> : !list.data?.length ? (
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
              <Button variant="outline" onClick={() => setOpen(open === k.uid ? null : k.uid)}>{open === k.uid ? "Close" : "Review"}</Button>
              {open === k.uid && <KycReview uid={k.uid} onDone={() => setOpen(null)} />}
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}

function KycReview({ uid, onDone }: { uid: string; onDone: () => void }) {
  const api = useApi();
  const qc = useQueryClient();
  const detail = useQuery({ queryKey: ["rider-kyc", "detail", uid], queryFn: () => api.admin.riderKycDetail(uid) });
  const [note, setNote] = useState("");
  const decide = useMutation({
    mutationFn: (approve: boolean) => api.admin.decideRiderKyc(uid, { approve, note: note.trim() || undefined }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["rider-kyc"] });
      onDone();
    },
  });
  if (detail.isLoading) return <Skeleton className="h-64" />;
  if (detail.error || !detail.data) return <ErrorState message={(detail.error as Error)?.message ?? "Not found"} />;
  const k: RiderKycReview = detail.data;
  const card = k.documents.id_card;
  return (
    <div className="space-y-4 border-t border-border pt-3">
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
        <dt className="text-muted">Name</dt><dd className="font-semibold">{k.full_name || "—"}</dd>
        <dt className="text-muted">Email</dt><dd>{k.email || "—"}</dd>
        <dt className="text-muted">Address</dt><dd>{k.residential_address || "—"}</dd>
        <dt className="text-muted">ID</dt><dd>{k.id_label ?? "—"}</dd>
      </dl>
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
          <Textarea aria-label="Note to the rider" value={note} onChange={(e) => setNote(e.target.value)}
            placeholder="What must the rider change? For example: the photo is blurred. They see this note." />
          {decide.error && <ErrorState message={(decide.error as Error).message} />}
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => decide.mutate(true)} loading={decide.isPending} disabled={!card.uploaded}>Verify rider</Button>
            <Button variant="outline" onClick={() => decide.mutate(false)} disabled={!note.trim() || decide.isPending}>Ask for a new photo</Button>
          </div>
        </>
      ) : (
        <Badge tone={STATUS_TONE[k.status] ?? "info"}>{STATUS_LABEL[k.status] ?? k.status}</Badge>
      )}
    </div>
  );
}

/** A KYC photo (or scanned PDF), fetched with the reviewer's sign-in: the files are private. A new photo has a new
 * upload time, so the one from before is never shown in its place. */
function KycFile({ uid, kind, uploadedAt, label, pdf = false }: { uid: string; kind: string; uploadedAt: string | null; label: string; pdf?: boolean }) {
  const api = useApi();
  const blob = useQuery({
    queryKey: ["rider-kyc", "file", uid, kind, uploadedAt], queryFn: () => api.admin.riderKycDocument(uid, kind), staleTime: Infinity,
  });
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!blob.data) return;
    const u = URL.createObjectURL(blob.data);
    setUrl(u);
    return () => URL.revokeObjectURL(u);
  }, [blob.data]);
  if (blob.error) return <p className="text-sm text-danger">{(blob.error as Error).message}</p>;
  if (!url) return <Skeleton className="h-40" />;
  return pdf ? (
    <a href={url} target="_blank" rel="noreferrer" className="text-sm font-semibold text-primary underline">Open the PDF</a>
  ) : (
    <a href={url} target="_blank" rel="noreferrer">
      {/* eslint-disable-next-line @next/next/no-img-element -- a private blob URL, not an optimisable image */}
      <img src={url} alt={label} className="max-h-56 w-full rounded-lg border border-border object-contain" />
    </a>
  );
}
