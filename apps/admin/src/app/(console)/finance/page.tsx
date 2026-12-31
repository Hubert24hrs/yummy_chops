"use client";

import { formatDateTime, formatNaira, formatPeriod, lagosDay, type RiderPayout, type Settlement } from "@gudmeal/api-client";
import { Badge, Button, Card, DataTable, ErrorState, Field, Input, Select, Skeleton, Stat } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { Dialog, DialogButtons, Refused } from "@/components/dialog";
import { InView } from "@/components/in-view";
import { ReasonButton } from "@/components/reason-button";
import { TransferDialog } from "@/components/transfer-dialog";
import { TryingAgain } from "@/components/trying-again";
import { useApi } from "@/lib/api";
import { READ_ONCE } from "@/lib/asking";
import { useReadAgain, useStep } from "@/lib/step";
import { accountName } from "@/lib/words";

/** One change on this page: which part of it shows a "no", which button was pressed, and how it is sent. */
type Change = { part: "statements" | "withdrawals"; on: string; send: () => Promise<unknown> };
/** What is asked before the change: the reference of the transfer, or whether they really want to. */
type Question = { statement: Settlement } | { withdrawal: RiderPayout; approve: boolean };

/** There can be nothing to pay: the shop has had its share already, or it owes something back. */
const isDue = (s: Settlement) => s.status !== "paid" && s.net_kobo > 0;
/** What to transfer now: less than the statement says when the shop has had to give something back since. */
const toPay = (s: Settlement) => s.payable_kobo ?? s.net_kobo;
const WITHDRAWALS = { requested: "Waiting", paid: "Paid", failed: "Came back" };
type Withdrawals = keyof typeof WITHDRAWALS;

export default function FinancePage() {
  const api = useApi();
  const readAgain = useReadAgain();
  const ledger = useQuery({ queryKey: ["ledger"], queryFn: () => api.admin.ledger(), ...READ_ONCE });
  // The transfers are made by hand from these two lists, and two people may have them open: what a colleague has paid goes from them.
  const settlements = useQuery({ queryKey: ["settlements"], queryFn: () => api.admin.settlements(), refetchInterval: 60_000 });
  const [shown, setShown] = useState<Withdrawals>("requested");
  const payouts = useQuery({ queryKey: ["payouts", shown], queryFn: () => api.admin.payouts(shown), refetchInterval: 60_000 });
  const [question, setQuestion] = useState<Question | null>(null);
  // One at a time for the whole page. After a "no" the lists are read again too: often a colleague was faster.
  const change = useStep(({ send }: Change) => send(), async () => { await readAgain(); setQuestion(null); }, readAgain);
  const working = (on: string) => change.busy && change.input?.on === on;
  /** Why the server said no: in the dialog as long as that is open. */
  const refused = (part: Change["part"]) => !question && change.error && change.input?.part === part && <InView><ErrorState message={change.error.message} /></InView>;
  const ask = (about: Question) => { change.clear(); setQuestion(about); };
  const close = () => setQuestion(null);
  // Whole days that are over: a day is only ever on one statement, so what a shop still sells today must wait for the next.
  const yesterday = lagosDay(new Date(), -1);
  const [end, setEnd] = useState(yesterday);
  const [made, setMade] = useState<number | null>(null);
  const generate = () => {
    const midnight = new Date(new Date(`${end}T00:00:00+01:00`).getTime() + 864e5).toISOString(); // after the last day
    setMade(null);
    change.run({ part: "statements", on: "new", send: async () => setMade((await api.admin.generateSettlements(midnight)).length) });
  };
  const paid = (s: Settlement, reference: string) =>
    change.run({ part: "statements", on: s.id, send: () => api.admin.markSettlementPaid(s.id, reference, toPay(s)) });
  const decide = ({ id }: RiderPayout, approve: boolean, reference?: string) =>
    change.run({ part: "withdrawals", on: `${id} ${approve}`, send: () => api.admin.decidePayout(id, approve, reference) });

  const tb = ledger.data?.trial_balance;
  const accounts = ledger.data?.accounts ?? [];
  const sum = (prefix: string, counts = (_kobo: number) => true) =>
    accounts.filter((a) => a.account.startsWith(prefix) && counts(a.balance_kobo)).reduce((s, a) => s + a.balance_kobo, 0);
  // One shop's debt does not make what we owe the others any less.
  const owed = (prefix: string) => formatNaira(sum(prefix, (kobo) => kobo > 0));
  const ahead = -sum("liability:restaurant:", (kobo) => kobo < 0);
  const statements = settlements.data && [...settlements.data.filter(isDue), ...settlements.data.filter((s) => !isDue(s))];

  return (
    <div className="space-y-6">
      <h1 className="font-display text-3xl">Finance</h1>
      {ledger.isError && ledger.data && <TryingAgain what="The balances on this page" />}
      {!tb ? (
        ledger.isFetching ? <Skeleton className="h-28" /> : <ErrorState message={ledger.error?.message ?? "Unavailable"} onRetry={() => ledger.refetch()} />
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <Stat label="Trial balance" value={tb.debits_kobo === tb.credits_kobo ? "Balanced" : "UNBALANCED"} tone={tb.debits_kobo === tb.credits_kobo ? "success" : "danger"}
            hint={`Dr ${formatNaira(tb.debits_kobo)} · Cr ${formatNaira(tb.credits_kobo)}`} />
          <Stat label="Held for open orders" value={formatNaira(sum("liability:customer_funds"))} />
          <Stat label="Owed to shops" value={owed("liability:restaurant:")}
            hint={`Riders ${owed("liability:rider:")}${ahead ? ` · shops have had ${formatNaira(ahead)} more than they earned` : ""}`} />
          <Stat label="Platform revenue" value={formatNaira(sum("revenue:"))} hint={`VAT since the start ${formatNaira(sum("liability:vat"))}`} />
        </div>
      )}

      <Card className="space-y-4 p-5">
        <h2 className="font-semibold">Shop settlements</h2>
        <div className="flex flex-wrap items-end gap-3">
          <Field label="Up to and including" htmlFor="to"><Input id="to" type="date" value={end} max={yesterday} onChange={(e) => setEnd(e.target.value)} /></Field>
          <Button className="min-h-11" onClick={generate} loading={working("new")} disabled={!end || change.busy}>Generate statements</Button>
        </div>
        <p className="text-xs text-muted">Each shop&apos;s statement starts where its last one ended. What shops sell today goes on the next one.</p>
        {made !== null && (
          <p role="status" className="text-sm">
            {made === 0 ? "Nothing new: no shop has earned or given back anything since its last statement." : `Statements made: ${made}`}
          </p>
        )}
        {refused("statements")}
        {settlements.isError && settlements.data && <TryingAgain what="This list" />}
        {!statements ? (
          settlements.isFetching ? <Skeleton className="h-48" /> : <ErrorState message={settlements.error?.message ?? "Unavailable"} onRetry={() => settlements.refetch()} />
        ) : (
          <DataTable rows={statements} rowKey={(s) => s.id} empty="No statements yet" columns={[
            { key: "r", header: "Shop", render: (s) => s.restaurant_name ?? s.restaurant_id },
            { key: "p", header: "Period", render: (s) => formatPeriod(s.period_start, s.period_end) },
            { key: "o", header: "Orders", render: (s) => s.orders_count },
            { key: "n", header: "Net", render: (s) => (
              <div>
                <strong>{formatNaira(s.net_kobo)}</strong>
                {isDue(s) && toPay(s) < s.net_kobo && (
                  <p className="text-xs text-danger">
                    {toPay(s) > 0 ? `Pay ${formatNaira(toPay(s))} now` : "Nothing to pay now"}: the shop has had to give something back since.
                  </p>
                )}
              </div>
            ) },
            { key: "b", header: "Pay into", render: (s) => (s.bank ? (
              <div>
                <p className="text-xs">{`${s.bank.bank_name ?? "Bank"} ••${s.bank.account_last4}`}</p>
                <p className="text-xs text-muted">{s.bank.account_name}</p>
              </div>
            ) : <span className="text-xs text-muted">No bank account yet</span>) },
            { key: "s", header: "Status", render: (s) => (s.net_kobo <= 0 ? <Badge>Nothing to pay out</Badge>
              : <Badge tone={s.status === "paid" ? "success" : "warning"}>{s.status === "paid" ? "Paid" : "Not paid yet"}</Badge>) },
            { key: "a", header: "", pinned: true, render: (s) => {
              const about = `${s.restaurant_name ?? s.restaurant_id}, ${formatPeriod(s.period_start, s.period_end)}`;
              if (isDue(s)) {
                return (
                  <Button size="sm" className="min-h-11" loading={working(s.id)} disabled={change.busy || toPay(s) <= 0} onClick={() => ask({ statement: s })}
                    aria-label={`Mark paid: ${about}`}>Mark paid</Button>
                );
              }
              return s.net_kobo > 0 && (
                <div className="max-w-40 space-y-1 break-words">
                  <p>{s.payout_reference}</p>
                  {/* A question about one transfer: when a colleague has sent another one meanwhile, it is over. */}
                  <CameBack key={s.payout_reference} about={about} kobo={s.net_kobo} reference={s.payout_reference}
                    send={(note) => api.admin.settlementCameBack(s.id, note, s.payout_reference)}>
                    <p>The shop is owed the money again. Its owner is asked to check the bank account, and you pay the statement with a new transfer.</p>
                  </CameBack>
                </div>
              );
            } },
          ]} />
        )}
      </Card>

      <Card className="space-y-4 p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="font-semibold">Rider withdrawals</h2>
          <div className="w-40">
            <Select value={shown} onChange={(e) => setShown(e.target.value as Withdrawals)} aria-label="Withdrawals to show">
              {Object.entries(WITHDRAWALS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
            </Select>
          </div>
        </div>
        {refused("withdrawals")}
        {payouts.isError && payouts.data && <TryingAgain what="This list" />}
        {!payouts.data ? (
          payouts.isFetching ? <Skeleton className="h-48" /> : <ErrorState message={payouts.error?.message ?? "Unavailable"} onRetry={() => payouts.refetch()} />
        ) : (
          <DataTable rows={payouts.data} rowKey={(p) => p.id} empty={shown === "requested" ? "No pending withdrawals" : "None yet"} columns={[
            { key: "r", header: "Rider", render: (p) => (
              <div>
                <p className="font-medium">{nameOf(p)}</p>
                {p.rider_phone && <p className="text-xs text-muted">{p.rider_phone}</p>}
              </div>
            ) },
            { key: "a", header: "Amount", render: (p) => <strong>{formatNaira(p.amount_kobo)}</strong> },
            { key: "b", header: "Pay into", render: (p) => (p.account_number ? (
              <div>
                <p className="font-mono">{p.account_number}</p>
                <p className="text-xs">{p.bank_name}</p>
                <p className="text-xs text-muted">{p.account_name}</p>
              </div>
            ) : shown === "requested" && (
              <span className="text-xs text-danger">No bank account was asked for. Reject it, so the rider asks again with one.</span>
            )) },
            { key: "t", header: "Requested", render: (p) => formatDateTime(p.requested_at) },
            { key: "x", header: "", pinned: true, render: (p) => {
              if (p.status !== "requested") {
                return (
                  <div className="max-w-40 space-y-1 break-words">
                    <p>{p.reference}</p>
                    {p.status === "paid" && (
                      <CameBack about={`${nameOf(p)}, ${formatNaira(p.amount_kobo)}`} kobo={p.amount_kobo} reference={p.reference}
                        send={(note) => api.admin.payoutCameBack(p.id, note)}>
                        <p>The money is in the rider&apos;s balance again. They are told to check their bank account, and to ask for it again.</p>
                      </CameBack>
                    )}
                  </div>
                );
              }
              const button = (approve: boolean, word: string) => (
                <Button size="sm" variant={approve ? "primary" : "outline"} className="min-h-11" loading={working(`${p.id} ${approve}`)} disabled={change.busy}
                  onClick={() => ask({ withdrawal: p, approve })} aria-label={`${word}: ${nameOf(p)}, ${formatNaira(p.amount_kobo)}`}>{word}</Button>
              );
              return <div className="flex flex-col items-start gap-2 sm:flex-row">{button(true, "Paid")}{button(false, "Reject")}</div>;
            } },
          ]} />
        )}
      </Card>

      {ledger.data && (
        <Card className="p-5">
          <h2 className="font-semibold">Chart of accounts</h2>
          <p className="mb-3 mt-1 text-xs text-muted">
            Not written down here: what the payment provider sends to our bank account, and VAT that was paid to the tax office. So our money
            at the provider only grows, our bank account falls with every payout, and the VAT is all VAT since the start.
          </p>
          <div className="grid gap-x-8 gap-y-1 text-sm sm:grid-cols-2">
            {accounts.map((a) => (
              <p key={a.account} className="flex justify-between gap-2 border-b border-border py-1">
                <span className="min-w-0 break-words">
                  {accountName(a.account)}
                  {accountName(a.account) !== a.account && <span className="block break-all font-mono text-xs text-muted">{a.account}</span>}
                </span>
                <span className="shrink-0 tabular-nums">{formatNaira(a.balance_kobo)}</span>
              </p>
            ))}
          </div>
        </Card>
      )}
      {question && ("statement" in question ? (
        <TransferDialog title={`Is ${question.statement.restaurant_name ?? question.statement.restaurant_id} paid?`} action="Mark paid" step={change} onClose={close}
          onSend={(reference) => paid(question.statement, reference)}>
          <Sent kobo={toPay(question.statement)} to={question.statement.bank && [question.statement.bank.bank_name, `••${question.statement.bank.account_last4}`, question.statement.bank.account_name]} />
        </TransferDialog>
      ) : question.approve ? (
        <TransferDialog title={`Is ${nameOf(question.withdrawal)} paid?`} action="Mark paid" step={change} onClose={close}
          onSend={(reference) => decide(question.withdrawal, true, reference)}>
          <Sent kobo={question.withdrawal.amount_kobo} to={[question.withdrawal.bank_name, question.withdrawal.account_number, question.withdrawal.account_name]} />
        </TransferDialog>
      ) : (
        <Dialog title="Reject this withdrawal request?" onClose={close} footer={
          <DialogButtons onClose={close}>
            <Button variant="danger" className="min-h-11" loading={change.busy} onClick={() => decide(question.withdrawal, false)}>Reject it</Button>
          </DialogButtons>
        }>
          <div className="space-y-4">
            <p className="text-sm">
              Nothing is sent. The {formatNaira(question.withdrawal.amount_kobo)} go back into the balance of {nameOf(question.withdrawal)}, who is told to ask support why.
            </p>
            <Refused error={change.error} />
          </div>
        </Dialog>
      ))}
    </div>
  );
}

const nameOf = (p: RiderPayout) => p.rider_name ?? p.rider_id;

/** What has to be on its way before somebody says that it is paid. `to`: the bank, the number and the name, as far as we know them. */
function Sent({ kobo, to }: { kobo: number; to?: (string | null | undefined)[] | null }) {
  const account = to?.filter(Boolean).join(", ");
  return <p className="break-words text-sm">Only when you have sent <strong>{formatNaira(kobo)}</strong>{account && <> to {account}</>}. This does not send any money.</p>;
}

/** The bank sent a transfer back that is marked as paid: a wrong or a closed account. */
function CameBack({ about, kobo, reference, send, children }: {
  about: string; kobo: number; reference: string | null; send: (note: string) => Promise<unknown>; children: ReactNode;
}) {
  return (
    <ReasonButton label="It came back" about={about} title="Did the bank send it back?" action="It came back" why="What the bank says (required)" send={send}>
      <p>Only when the transfer of {formatNaira(kobo)}{reference && ` with the reference ${reference}`} is on our own account again.</p>
      {children}
    </ReasonButton>
  );
}
