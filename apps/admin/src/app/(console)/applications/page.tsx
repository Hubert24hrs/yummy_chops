"use client";

import { formatDateTime } from "@gudmeal/api-client";
import { Badge, Button, Card, EmptyState, ErrorState, Field, Select, Skeleton, Textarea, cn } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { InView } from "@/components/in-view";
import { TryingAgain } from "@/components/trying-again";
import { useApi } from "@/lib/api";
import { READ_ONCE } from "@/lib/asking";
import { useReadAgain, useStep } from "@/lib/step";

/** What a business application is for: the service its shop will appear under (ADR-0025). */
const BUSINESS_KINDS: Record<string, string> = {
  food: "Restaurant", pharmacy: "Pharmacy", beauty: "Beauty & Skin Care shop", grocery: "Supermarket or store", market: "Market shopper",
};

/** One answer from the form, readable: branch addresses (ADR-0028) one per line, lists joined. */
function answer(key: string, value: unknown): string {
  if (key === "branches" && Array.isArray(value)) {
    if (!value.length) return "None (one address)";
    return value.map((b: { address?: string; area?: string; manager_phone?: string | null }) =>
      [b.address, b.area, b.manager_phone].filter(Boolean).join(", ")).join("\n");
  }
  return Array.isArray(value) ? value.join(", ") : String(value ?? "—");
}

export default function ApplicationsPage() {
  const api = useApi();
  const readAgain = useReadAgain();
  const [status, setStatus] = useState("submitted");
  const [notes, setNotes] = useState<Record<string, string>>({});
  const apps = useQuery({ queryKey: ["applications", status], queryFn: () => api.admin.applications(status || undefined), ...READ_ONCE });
  // One at a time. After a "no" the list is read again too: often a colleague was faster.
  const decide = useStep(({ id, approve }: { id: string; approve: boolean }) => api.admin.decideApplication(id, approve, notes[id]), readAgain, readAgain);
  const button = (id: string, name: string, approve: boolean) => (
    <Button variant={approve ? "primary" : "outline"} className="min-h-11" aria-label={`${approve ? "Approve" : "Reject"}: ${name}`} disabled={decide.busy}
      loading={decide.busy && decide.input?.id === id && decide.input.approve === approve} onClick={() => decide.run({ id, approve })}>{approve ? "Approve" : "Reject"}</Button>
  );
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="font-display text-3xl">Verification queue</h1>
        <Select value={status} onChange={(e) => setStatus(e.target.value)} className="w-44" aria-label="Status">
          <option value="submitted">Submitted</option><option value="approved">Approved</option><option value="rejected">Rejected</option><option value="">All</option>
        </Select>
      </div>
      {decide.error && <InView><ErrorState message={decide.error.message} /></InView>}
      {apps.isError && apps.data && <TryingAgain what="This list" />}
      {!apps.data ? (
        apps.isFetching ? <Skeleton className="h-64" /> : <ErrorState message={apps.error?.message ?? "Unavailable"} onRetry={() => apps.refetch()} />
      ) : !apps.data.length ? (
        <EmptyState title="Queue is clear" body="New business and rider applications appear here." />
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          {apps.data.map((a) => {
            const name = String(a.data.business_name ?? a.data.full_name ?? "Applicant");
            return (
              <Card key={a.id} className="space-y-3 p-5">
                <div className="flex items-center justify-between gap-3">
                  <h2 className="min-w-0 break-words font-semibold">{name}</h2>
                  <Badge tone={a.type === "restaurant" ? "progress" : "info"}>{a.type === "restaurant" ? BUSINESS_KINDS[String(a.data.vertical ?? "food")] ?? "Business" : "Rider"}</Badge>
                </div>
                <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-sm">
                  {Object.entries(a.data).filter(([k]) => !["location", "document_paths"].includes(k)).map(([k, v]) => (
                    <div key={k} className="contents"><dt className="text-muted">{k.replaceAll("_", " ")}</dt>
                      <dd className={cn("min-w-0 break-words", k === "branches" && "whitespace-pre-line")}>{answer(k, v)}</dd></div>
                  ))}
                </dl>
                <p className="text-xs text-muted">Submitted {formatDateTime(a.submitted_at)}</p>
                {a.document_paths.length > 0 && (
                  <p className="text-xs text-muted">
                    {a.document_paths.length === 1 ? "1 document came with it. It" : `${a.document_paths.length} documents came with it. They`} can&apos;t be opened here yet.
                  </p>
                )}
                {a.status === "submitted" || a.status === "in_review" ? (
                  <>
                    <Field label="Reason (the applicant can read it)" htmlFor={`reason-${a.id}`}>
                      <Textarea id={`reason-${a.id}`} maxLength={500} value={notes[a.id] ?? ""} disabled={decide.busy} onChange={(e) => setNotes({ ...notes, [a.id]: e.target.value })} />
                    </Field>
                    <div className="flex gap-2">{button(a.id, name, true)}{button(a.id, name, false)}</div>
                  </>
                ) : (
                  <div className="space-y-1">
                    <Badge tone={a.status === "approved" ? "success" : "danger"}>{a.status === "approved" ? "Approved" : "Rejected"}</Badge>
                    {a.decision_reason && <p className="break-words text-sm">{a.decision_reason}</p>}
                  </div>
                )}
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
