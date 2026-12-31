"use client";

import { ApiError, type Bank, type BankDetails, type BankDetailsAnswer, type CustomerRefund, type Tone } from "@gudmeal/api-client";
import { Badge, Button, Card, ErrorState, Field, Input, Price, Skeleton, cn } from "@gudmeal/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { LONG_LABEL, Problem } from "@/components/order-parts";
import { Sheet } from "@/components/sheet";
import { useApi } from "@/lib/api";
import { useAction } from "@/lib/order-actions";

const STATES: Record<CustomerRefund["status"], { label: string; tone: Tone }> = {
  reviewing: { label: "Being checked", tone: "info" },
  on_the_way: { label: "On its way", tone: "progress" },
  needs_details: { label: "Waiting for you", tone: "warning" },
  paid_back: { label: "Paid back", tone: "success" },
  declined: { label: "Not approved", tone: "neutral" },
};
const MOVES_ON = new Set<CustomerRefund["status"]>(["reviewing", "on_the_way", "needs_details"]);
/** An account, and what the bank said about it. */
type Found = BankDetails & { bank_name: string; account_name: string };

/**
 * What goes back to the customer for an order, one card per refund. When and where is only said by the server's `text`.
 * `expected`: the order says that money goes back, so a list that is missing is missed. `late`: somebody may have paid too
 * late or twice. That money goes back by itself, but its refund is only written a moment after the payment: an empty list is
 * asked for again a few times. `news`: what they belong to, read from the server every few seconds; when it changes, there
 * may be another refund.
 */
export function RefundCards({ orderId, expected = false, late = false, news }: { orderId: string; expected?: boolean; late?: boolean; news: unknown }) {
  const api = useApi();
  const qc = useQueryClient();
  const newsCame = useRef(0);
  const refunds = useQuery({
    queryKey: ["refunds", orderId], networkMode: "always",
    queryFn: async () => {
      try {
        return await api.orders.refunds(orderId);
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) return null; // somebody in a group who paid nothing
        throw error;
      }
    },
    refetchInterval: ({ state: { data } }) => {
      if (data === null) return false;
      if (data?.length) return data.some((r) => MOVES_ON.has(r.status)) ? 30_000 : false;
      if (late && Date.now() - newsCame.current < 30_000) return 5_000;
      return expected ? 30_000 : false;
    },
  });
  useEffect(() => {
    newsCame.current = Date.now();
    void qc.invalidateQueries({ queryKey: ["refunds", orderId] });
  }, [qc, orderId, news]);
  if (refunds.data === undefined) {
    if (!expected) return null;
    return refunds.error ? <ErrorState message={refunds.error.message} onRetry={() => refunds.refetch()} /> : <Skeleton className="h-28" />;
  }
  return refunds.data?.map((r) => <RefundCard key={r.id} orderId={orderId} refund={r} />);
}

function RefundCard({ orderId, refund: r }: { orderId: string; refund: CustomerRefund }) {
  const api = useApi();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [found, setFound] = useState<Found | null>(null);
  const send = useAction<BankDetailsAnswer<CustomerRefund>, BankDetails>({
    mutationFn: (account) => api.orders.refundBankDetails(orderId, r.id, account),
    onSuccess: ({ sent, refund, bank_name, account_name }, account) => {
      if (!sent) return setFound({ ...account, bank_name, account_name });
      if (refund) {
        qc.setQueryData<CustomerRefund[]>(["refunds", orderId], (rows) => rows?.map((row) => (row.id === refund.id ? refund : row)));
      }
      setOpen(false);
    },
    onSettled: (answer) => {
      if (!answer || answer.sent) void qc.invalidateQueries({ queryKey: ["refunds", orderId] });
    },
  });
  const state = STATES[r.status];
  const missing = r.status === "needs_details";
  return (
    <Card className="space-y-3 p-5 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-base font-semibold">Refund of <Price kobo={r.amount_kobo} /></h2>
        {state && <Badge tone={state.tone}>{state.label}</Badge>}
      </div>
      <p>{r.text}</p>
      {missing && (
        <Button className={cn("min-h-11", LONG_LABEL)} onClick={() => { send.reset(); setFound(null); setOpen(true); }}>Add bank details</Button>
      )}
      {send.data?.sent && <p role="status" className="font-semibold text-secondary">Sent</p>}
      {open && missing
        ? <BankDetailsSheet amount={r.amount_kobo} found={found} send={send} onChange={() => { send.reset(); setFound(null); }} onClose={() => setOpen(false)} />
        : <Problem error={send.error} />}
    </Card>
  );
}

/** The account for a refund: first whose it is, and only after a clear yes to that name it is sent there. */
function BankDetailsSheet({ amount, found, send, onChange, onClose }: {
  amount: number; found: Found | null; onChange: () => void; onClose: () => void;
  send: { mutate: (account: BankDetails) => void; isPending: boolean; error: Error | null };
}) {
  const [bank, setBank] = useState<Bank | null>(null);
  const [number, setNumber] = useState("");
  const [again, setAgain] = useState(false); // back from the question
  const [wrong, setWrong] = useState<{ bank?: string; number?: string }>({});
  const numberField = useRef<HTMLInputElement>(null);
  const question = useRef<HTMLParagraphElement>(null);
  useEffect(() => { if (found) question.current?.focus(); }, [found]);
  const wide = cn("min-h-12", LONG_LABEL);

  function check() {
    const problems = {
      bank: bank ? undefined : "Choose your bank",
      number: number.length === 10 ? undefined : "Enter the 10 digits of your account number",
    };
    setWrong(problems);
    if (bank && !problems.number) send.mutate({ bank_code: bank.code, account_number: number });
  }

  if (found) {
    return (
      <Sheet open onClose={onClose} title="Is this your account?" footer={
        <>
          <Button block size="lg" className={wide} loading={send.isPending}
            onClick={() => send.mutate({ bank_code: found.bank_code, account_number: found.account_number, confirm: true })}>
            Yes, send it there
          </Button>
          <Button variant="ghost" block size="lg" className={wide} disabled={send.isPending} onClick={() => { setAgain(true); onChange(); }}>
            No, change it
          </Button>
        </>
      }>
        <div className="space-y-4">
          <p ref={question} tabIndex={-1} className="rounded-lg bg-surface-muted p-4 outline-none">
            <strong className="block break-words text-lg">{found.account_name}</strong>
            <span className="block">{found.bank_name}</span>
            <span className="block tabular-nums">{found.account_number}</span>
          </p>
          <p className="text-sm">We send <strong><Price kobo={amount} /></strong> to this account.</p>
          <Problem error={send.error} />
        </div>
      </Sheet>
    );
  }
  return (
    <Sheet open onClose={onClose} title="Where should we send it?" footer={
      <Button block size="lg" className={wide} loading={send.isPending} onClick={check}>Check the account</Button>
    }>
      <div className="space-y-4">
        <BankChoice bank={bank} error={wrong.bank} disabled={send.isPending} onChoose={(chosen) => {
          setBank(chosen);
          setWrong((w) => ({ ...w, bank: undefined }));
          if (chosen) numberField.current?.focus();
        }} />
        <Field label="Account number" htmlFor="refund-account" hint="10 digits. We show you the name on the account before anything is sent." error={wrong.number}>
          <Input ref={numberField} id="refund-account" value={number} inputMode="numeric" autoComplete="off" autoFocus={again} disabled={send.isPending}
            onChange={(e) => { setNumber(e.target.value.replace(/\D/g, "").slice(0, 10)); setWrong((w) => ({ ...w, number: undefined })); }} />
        </Field>
        <Problem error={send.error} />
      </div>
    </Sheet>
  );
}

/** The bank from the list, with a search: there are far more banks than fit on a screen. */
function BankChoice({ bank, error, disabled, onChoose }: { bank: Bank | null; error?: string; disabled: boolean; onChoose: (bank: Bank | null) => void }) {
  const api = useApi();
  const [q, setQ] = useState("");
  const [again, setAgain] = useState(false);
  const banks = useQuery({ queryKey: ["banks"], queryFn: () => api.banks(), staleTime: Infinity, networkMode: "always" });
  if (bank) {
    return (
      <div className="space-y-1.5">
        <p className="text-sm font-semibold">Bank</p>
        <div className="flex items-center justify-between gap-3 rounded-md border border-border px-3 py-1 text-sm">
          <span className="min-w-0 break-words">{bank.name}</span>
          <Button variant="ghost" className="min-h-11" aria-label="Change the bank" disabled={disabled}
            onClick={() => { setAgain(true); onChoose(null); }}>
            Change
          </Button>
        </div>
      </div>
    );
  }
  if (!banks.data?.length) {
    if (banks.isFetching) return <Skeleton className="h-44" />;
    return <ErrorState message={banks.error?.message ?? "The list of banks is empty right now."} onRetry={() => banks.refetch()} />;
  }
  const words = q.trim().toLowerCase().split(/\s+/);
  const matches = banks.data.filter((b) => {
    const names = [b.name, ...(b.also ?? [])].join(" ").toLowerCase(); // people know most banks by a short name: "GTB"
    return words.every((w) => names.includes(w));
  });
  return (
    <div className="space-y-2">
      <Field label="Bank" htmlFor="refund-bank" error={error}>
        <Input id="refund-bank" type="search" value={q} autoComplete="off" autoFocus={again} placeholder="Search for your bank" onChange={(e) => setQ(e.target.value)} />
      </Field>
      {matches.length > 0 ? (
        <ul aria-label="Banks" className="max-h-56 divide-y divide-border overflow-y-auto rounded-md border border-border">
          {matches.map((b) => (
            <li key={`${b.code} ${b.name}`}>
              <button type="button" className="min-h-11 w-full px-3 py-2 text-left text-sm hover:bg-surface-muted" onClick={() => { setQ(""); onChoose(b); }}>
                {b.name}
              </button>
            </li>
          ))}
        </ul>
      ) : <p role="status" className="text-sm text-muted">No bank with this name. Try its full name.</p>}
    </div>
  );
}
