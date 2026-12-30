"use client";

import { ApiError, formatNaira, type BankDetails, type BankDetailsAnswer, type Refund } from "@gudmeal/api-client";
import { Button, ErrorState, Field, Input, Select, Skeleton, Textarea } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Dialog, DialogButtons, LONG_LABEL, Refused } from "@/components/dialog";
import { useApi } from "@/lib/api";
import { SAYS_SO } from "@/lib/asking";
import { useMe } from "@/lib/can";
import { alsoBack, BEARER, inParts, namesOf, paidAllTheSame } from "@/lib/refunds";

export type RefundJob = "approve" | "reject" | "again" | "look_up" | "bank";
interface Props {
  refund: Refund;
  /** The page's step. `send` gives the refund as it is afterwards; null: nothing was done yet, the dialog goes on. */
  step: { run: (send: () => Promise<Refund | null>) => void; busy: boolean; error: Error | null };
  onClose: () => void;
}

/** What somebody who looks after the money can do about a refund. */
export function RefundJobDialog({ job, ...props }: Props & { job: RefundJob }) {
  if (job === "again") return <TryAgain {...props} />;
  if (job === "look_up") return <LookUp {...props} />;
  if (job === "bank") return <EnterBankDetails {...props} />;
  return <Decide {...props} approve={job === "approve"} />;
}

/** Whether the server says no because of the number that somebody gave, or has to give. */
const isAboutNumber = (error: unknown): error is ApiError => error instanceof ApiError && error.details.field === "provider_refund_id";

/** The number that a refund has on the payment provider's own pages. What is wrong with it is said here. */
function ProviderNumber({ value, error, onChange }: { value: string; error: unknown; onChange: (value: string) => void }) {
  const wrong = isAboutNumber(error);
  return (
    <Field label="The refund's number at the payment provider" htmlFor="refund-number" error={wrong ? error.message : undefined}>
      <Input id="refund-number" autoComplete="off" value={value} maxLength={120} aria-invalid={wrong} onChange={(e) => onChange(e.target.value)} />
    </Field>
  );
}

function Summary({ refund: r }: { refund: Refund }) {
  return (
    <div className="space-y-1 break-words rounded-md bg-surface-muted p-3 text-sm">
      <p><strong>{formatNaira(r.amount_kobo)}</strong> for the customer. {r.reason_label ?? r.reason}{namesOf(r.things) && `: ${namesOf(r.things)}`}</p>
      {inParts(r.parts) && <p className="text-muted">{inParts(r.parts)}</p>}
      <p>{BEARER[r.liability] ?? r.liability} bears it.</p>
      {paidAllTheSame(r).map((line) => <p key={line}>{line}</p>)}
      {alsoBack(r) && <p className="font-semibold">{alsoBack(r)}</p>}
    </div>
  );
}

const NOT_TWICE = "Then nothing is sent a second time. We ask the payment provider about its number there, and put the refund on our books.";

function Decide({ refund: r, approve, step, onClose }: Props & { approve: boolean }) {
  const api = useApi();
  const me = useMe();
  const [note, setNote] = useState("");
  const [made, setMade] = useState(false); // by somebody of us, on the payment provider's own pages
  const [number, setNumber] = useState("");
  return (
    <Dialog title={approve ? "Approve this refund?" : "Don't approve this refund?"} onClose={onClose} footer={
      <DialogButtons onClose={onClose}>
        <Button variant={approve ? "primary" : "danger"} className={LONG_LABEL} loading={step.busy} disabled={made && !number.trim()}
          onClick={() => step.run(() => api.admin.decideRefund(r.id, approve, note.trim() || undefined, made ? number.trim() : undefined))}>
          {!approve ? "Don't approve it" : made ? "Put it on our books" : `Approve ${formatNaira(r.amount_kobo)}`}
        </Button>
      </DialogButtons>
    }>
      <div className="space-y-4">
        <Summary refund={r} />
        {approve ? r.requested_by === me.data?.uid && (
          <p className="rounded-md bg-accent-soft p-3 text-sm">
            You asked for this refund yourself, so somebody else who looks after the money has to agree to it. You can only do it when there is nobody else.
          </p>
        ) : <p className="text-sm">The customer does not get this money back.{r.ticket_id && " Their request opens again, and support reads your note there."}</p>}
        {approve && r.provider_refund_id !== undefined && ( // an older server, which does not send it, would not see the number and pay twice
          <fieldset disabled={step.busy} className="min-w-0 space-y-3">
            <label className="flex min-h-11 cursor-pointer items-center gap-3 text-sm">
              <input type="checkbox" className="size-5 shrink-0 accent-primary" checked={made} onChange={(e) => setMade(e.target.checked)} />
              It was made on the payment provider&apos;s own pages already
            </label>
            {made && (
              <>
                <p className="text-sm">{NOT_TWICE}</p>
                <ProviderNumber value={number} error={step.error} onChange={setNumber} />
              </>
            )}
          </fieldset>
        )}
        <Field label={approve ? "Note (optional)" : "Why not? (optional)"} htmlFor="refund-note" hint="Only our team reads it.">
          <Textarea id="refund-note" value={note} maxLength={500} disabled={step.busy} onChange={(e) => setNote(e.target.value)} />
        </Field>
        <Refused error={isAboutNumber(step.error) ? null : step.error} />
      </div>
    </Dialog>
  );
}

function TryAgain({ refund: r, step, onClose }: Props) {
  const api = useApi();
  return (
    <Dialog title="Send this refund again?" onClose={onClose} footer={
      <DialogButtons onClose={onClose}>
        <Button className={LONG_LABEL} loading={step.busy} onClick={() => step.run(() => api.admin.retryRefund(r.id))}>Send {formatNaira(r.amount_kobo)} again</Button>
      </DialogButtons>
    }>
      <div className="space-y-4">
        <Summary refund={r} />
        <p className="text-sm">We first ask the payment provider how the last try ended. If the money went back after all, it is not sent a second time.</p>
        <Refused error={step.error} />
      </div>
    </Dialog>
  );
}

/** The provider never said how a refund ended: somebody looks on its own pages. Of one that did not go through, all that can
 * be found there is that somebody of us made it by hand. */
function LookUp({ refund: r, step, onClose }: Props) {
  const api = useApi();
  const failed = r.status === "failed";
  const [made, setMade] = useState<boolean | null>(failed || null);
  const [note, setNote] = useState("");
  const [number, setNumber] = useState("");
  const [asksNumber, setAsksNumber] = useState(failed); // the server can't find it without its number
  const complete = made !== null && note.trim().length >= 5 && (!failed || !!number.trim());
  const send = () => step.run(async () => {
    try {
      return await api.admin.refundOutcome(r.id, made!, note.trim(), number.trim() || undefined);
    } catch (error) {
      if (isAboutNumber(error)) setAsksNumber(true);
      throw error;
    }
  });
  return (
    <Dialog title={failed ? "Was this refund made already?" : "How did this refund turn out?"} onClose={onClose} footer={
      <DialogButtons onClose={onClose}>
        <Button className={LONG_LABEL} loading={step.busy} disabled={!complete} onClick={send}>{failed ? "Put it on our books" : "Save what I found"}</Button>
      </DialogButtons>
    }>
      <fieldset disabled={step.busy} className="min-w-0 space-y-4">
        {failed ? (
          <p className="break-words text-sm">
            Did one of us give back <strong>{formatNaira(r.amount_kobo)}</strong> on the payment provider&apos;s own pages? {NOT_TWICE} If only a part was
            given back there, give the number of that part: we put it on our books and send the rest.
          </p>
        ) : (
          <>
            <p className="break-words text-sm">
              Look for the refund of <strong>{formatNaira(r.amount_kobo)}</strong> on the payment provider&apos;s own pages
              {r.provider_refund_id && <>. Its number there is <strong>{r.provider_refund_id}</strong></>}. We ask the payment provider too, and what it says counts.
            </p>
            <fieldset>
              <legend className="text-sm font-semibold">What do its pages say?</legend>
              {([[true, "The money went back"], [false, "The money did not go back"]] as const).map(([value, label]) => (
                <label key={label} className="flex min-h-11 items-center gap-3 text-sm">
                  <input type="radio" name="refund-made" className="size-5 shrink-0 accent-primary" checked={made === value} onChange={() => setMade(value)} /> {label}
                </label>
              ))}
            </fieldset>
          </>
        )}
        <Field label="What did you find?" htmlFor="refund-found" hint="At least 5 characters. Only our team reads it.">
          <Textarea id="refund-found" value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
        </Field>
        {asksNumber && <ProviderNumber value={number} error={step.error} onChange={setNumber} />}
        <Refused error={isAboutNumber(step.error) ? null : step.error} />
      </fieldset>
    </Dialog>
  );
}

/** The customer told us their account: first whose it is, and only after a yes to that name the money is sent there. */
function EnterBankDetails({ refund: r, step, onClose }: Props) {
  const api = useApi();
  const banks = useQuery({ queryKey: ["banks"], queryFn: () => api.banks(), staleTime: Infinity, ...SAYS_SO });
  const [account, setAccount] = useState<BankDetails>({ bank_code: "", account_number: "" });
  const [found, setFound] = useState<BankDetailsAnswer<Refund> | null>(null);
  const change = (patch: Partial<BankDetails>) => { setFound(null); setAccount((a) => ({ ...a, ...patch })); };
  const check = () => step.run(async () => {
    setFound(await api.admin.refundBankDetails(r.id, account));
    return null;
  });
  const send = () => step.run(async () => (await api.admin.refundBankDetails(r.id, { ...account, confirm: true })).refund ?? r);
  return (
    <Dialog title={found ? "Is this the customer's account?" : "Where should we send this refund?"} onClose={onClose} footer={
      <DialogButtons onClose={onClose}>
        {found ? (
          <>
            <Button variant="outline" className={LONG_LABEL} disabled={step.busy} onClick={() => setFound(null)}>No, change it</Button>
            <Button className={LONG_LABEL} loading={step.busy} onClick={send}>Yes, send {formatNaira(r.amount_kobo)}</Button>
          </>
        ) : (
          <Button className={LONG_LABEL} loading={step.busy} disabled={!account.bank_code || account.account_number.length !== 10} onClick={check}>Check the account</Button>
        )}
      </DialogButtons>
    }>
      <div className="space-y-4">
        {found ? (
          <p role="status" className="break-words rounded-md bg-surface-muted p-4 text-sm">
            <strong className="block text-lg">{found.account_name}</strong>
            <span className="block">{found.bank_name}</span>
            <span className="block tabular-nums">{account.account_number}</span>
          </p>
        ) : !banks.data?.length ? (
          banks.isFetching ? <Skeleton className="h-36" />
            : <ErrorState message={banks.error?.message ?? "The list of banks is empty right now."} onRetry={() => banks.refetch()} />
        ) : (
          <fieldset disabled={step.busy} className="min-w-0 space-y-4">
            <p className="text-sm">Ask the customer for the account that {formatNaira(r.amount_kobo)} should go to.</p>
            <Field label="Bank" htmlFor="refund-bank">
              <Select id="refund-bank" value={account.bank_code} onChange={(e) => change({ bank_code: e.target.value })}>
                <option value="">Choose the bank…</option>
                {banks.data.map((b) => <option key={`${b.code} ${b.name}`} value={b.code}>{b.name}</option>)}
              </Select>
            </Field>
            <Field label="Account number" htmlFor="refund-account" hint="10 digits. You see the name on the account before anything is sent.">
              <Input id="refund-account" inputMode="numeric" autoComplete="off" value={account.account_number}
                onChange={(e) => change({ account_number: e.target.value.replace(/\D/g, "").slice(0, 10) })} />
            </Field>
          </fieldset>
        )}
        <Refused error={step.error} />
      </div>
    </Dialog>
  );
}
