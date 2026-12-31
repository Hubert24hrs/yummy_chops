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

/** What the two forms ask, in the order in which somebody checks it. */
const ASKED: Record<string, string> = {
  vertical: "Kind of business", pcn_licence_number: "PCN premises licence", cac_number: "CAC number", cuisines: "Cuisines",
  contact_name: "Contact person", contact_phone: "Phone number", phone: "WhatsApp number", email: "Email",
  address: "Address", area: "Area", branches: "Other branches", residential_address: "Home address", city: "City",
  vehicle: "Vehicle", plate_number: "Number plate", licence_number: "Driving licence",
  bank_name: "Bank", bank_account_name: "Name on the account", bank_account_last4: "Bank account (last 4)",
};
const IN_WORDS: Record<string, Record<string, string>> = { vertical: BUSINESS_KINDS, vehicle: { bicycle: "Bicycle", motorcycle: "Motorcycle", car: "Car" } };
/** The name stands above, the place is the address, and of the documents there is a line of its own. */
const ELSEWHERE = ["business_name", "full_name", "location", "document_paths"];

/** One answer from the form, readable: branch addresses (ADR-0028) one per line, lists with commas. */
function answer(key: string, value: unknown): string {
  if (key === "branches" && Array.isArray(value)) {
    return value.map((b: { branch_name?: string | null; address?: string; area?: string; manager_phone?: string | null }) =>
      [b.branch_name, b.address, b.area, b.manager_phone].filter(Boolean).join(", ")).join("\n");
  }
  if (Array.isArray(value)) return value.join(", ");
  return IN_WORDS[key]?.[String(value)] ?? String(value ?? "");
}

/** What somebody wrote, without the questions that they left open. One that this page does not know yet comes last, under its own name. */
function answers(data: Record<string, unknown>): { key: string; label: string; text: string }[] {
  const keys = [...Object.keys(ASKED), ...Object.keys(data).filter((key) => !(key in ASKED) && !ELSEWHERE.includes(key))];
  const sells = (data.vertical ?? "food") === "food" ? ASKED.cuisines : "What they sell";
  return keys.map((key) => ({ key, label: (key === "cuisines" ? sells : ASKED[key]) ?? key.replaceAll("_", " "), text: answer(key, data[key]) })).filter(({ text }) => text.trim());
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
        <div>
          <h1 className="font-display text-3xl">Applications</h1>
          <p className="text-sm text-muted">Shops and riders who want to join Yummy Chops.</p>
        </div>
        <div className="w-44 max-w-full">
          <Select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status">
            <option value="submitted">Submitted</option><option value="approved">Approved</option><option value="rejected">Rejected</option><option value="">All</option>
          </Select>
        </div>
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
                  {answers(a.data).map(({ key, label, text }) => (
                    <div key={key} className="contents"><dt className="text-muted">{label}</dt>
                      <dd className={cn("min-w-0 break-words", key === "branches" && "whitespace-pre-line")}>{text}</dd></div>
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
