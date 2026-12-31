"use client";

import { ApiError, type HubItem, type OrderStatus } from "@gudmeal/api-client";
import { Badge, Button, Card, DataTable, EmptyState, ErrorState, Field, Input, Select, Skeleton, cn } from "@gudmeal/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Hand, PackageCheck } from "lucide-react";
import { useRef, useState, type ReactNode } from "react";
import { Dialog, DialogButtons, LONG_LABEL, Refused } from "@/components/dialog";
import { InView } from "@/components/in-view";
import { TryingAgain } from "@/components/trying-again";
import { useApi } from "@/lib/api";
import { READ_ONCE, SAYS_SO } from "@/lib/asking";
import { useStep } from "@/lib/step";

const CODE = /^(YCW|GMW)[2-9A-HJ-NP-Z]{8}$/; // GMW: made before the platform's name changed
const clean = (raw: string) => raw.toUpperCase().replace(/[\s-]/g, "");
/** Nobody goes on with these packages: our team stopped them, or they were called off. The answer to their scan says where
 * they stay, and that is no fault of whoever scanned them. */
const STOPPED: OrderStatus[] = ["disputed", "refund_pending", "refunded", "partially_refunded", "cancelled"];
const isStopped = ({ status, stage }: HubItem) => STOPPED.includes(status) && stage !== "delivered";
const packages = (n: number) => (n === 1 ? "1 package" : `${n} packages`);

/** Where somebody works is kept in this browser, so that the page starts there. A browser that keeps nothing starts at the first hub. */
const MY_HUB = "gudmeal.hub.v1";
const myHub = (): string | null => { try { return window.localStorage.getItem(MY_HUB); } catch { return null; } };
const keepHub = (id: string) => { try { window.localStorage.setItem(MY_HUB, id); } catch { /* it is only a convenience */ } };

type Scan = { kind: "receive" | "arrive"; code: string } | { kind: "collect"; code: string; pin: string };
/** What the server said to the last scan, or to the last load that left. */
type Answer = { item: HubItem } | { departed: string[]; skipped: { tracking_code: string; reason: string }[] };

/** Hub console: receive packages, send loads with a carrier, take arrivals and hand over collections. */
export default function HubsPage() {
  const api = useApi();
  const qc = useQueryClient();
  const hubs = useQuery({ queryKey: ["hubs"], queryFn: () => api.admin.hubs(), ...READ_ONCE });
  const [chosen, setChosen] = useState(myHub); // read once: a choice in another tab must not move this one to another hub
  const hub = hubs.data?.find((h) => h.id === chosen) ?? hubs.data?.[0];
  const hubId = hub?.id ?? "";
  const board = useQuery({
    queryKey: ["hub-board", hubId], queryFn: () => api.admin.hubBoard(hubId), enabled: Boolean(hubId), refetchInterval: 20_000, ...SAYS_SO,
  });
  const field = useRef<HTMLInputElement>(null);
  const [typed, setTyped] = useState("");
  const [wrong, setWrong] = useState(false); // what was typed is no tracking number
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [handing, setHanding] = useState<string | null>(null); // the package that somebody collects
  const [selected, setSelected] = useState<string[]>([]);
  const [trip, setTrip] = useState("");
  const refresh = () => void qc.invalidateQueries({ queryKey: ["hub-board", hubId] });

  const scan = useStep(
    (what: Scan) => (what.kind === "collect" ? api.admin.collectWaybill(hubId, what.code, what.pin)
      : what.kind === "arrive" ? api.admin.arriveWaybill(hubId, what.code) : api.admin.receiveWaybill(hubId, what.code)),
    (item) => {
      setAnswer({ item });
      setHanding(null);
      setTyped((now) => (clean(now) === item.tracking_code ? "" : now)); // the next number may be there already
      refresh();
    },
    () => { if (!handing) field.current?.select(); }, // the next scan writes over the number that did not work
  );
  const depart = useStep(() => api.admin.departWaybills(hubId, selected, trip.trim()), (load) => {
    setAnswer(load);
    setSelected([]);
    setTrip("");
    refresh();
  });
  const busy = scan.busy || depart.busy;
  const problem = scan.error ?? depart.error;
  const ready = selected.length > 0 && trip.trim().length > 1;
  /** Before every step: what was said to the last one is over. A step that starts forgets its own old error by itself, and
   * must not be cleared: with a double press it is on its way already, and nobody would hear how it ended. */
  const forget = () => { setAnswer(null); setWrong(false); };
  const take = (kind: "receive" | "arrive", code: string) => { forget(); depart.clear(); scan.run({ kind, code }); };
  const send = () => { forget(); scan.clear(); depart.run(); };
  const ask = (code: string) => { forget(); scan.clear(); depart.clear(); setHanding(code); };
  const move = (to: string) => { setChosen(to); keepHub(to); setSelected([]); forget(); scan.clear(); depart.clear(); };
  /** With the number in the field, if it is one. */
  const withTyped = (go: (code: string) => void) => {
    const code = clean(typed);
    if (CODE.test(code)) return go(code);
    forget();
    scan.clear();
    depart.clear();
    setWrong(true);
    field.current?.select();
  };

  const b = board.data;
  const toggle = (code: string) => setSelected((s) => (s.includes(code) ? s.filter((c) => c !== code) : [...s, code]));
  const base = [
    { key: "t", header: "Tracking", render: (x: HubItem) => <span className="font-mono text-xs font-bold">{x.tracking_code}</span> },
    { key: "r", header: "Route", render: (x: HubItem) => `${x.origin} → ${x.destination}` },
    { key: "p", header: "Package", render: (x: HubItem) => `${x.size}, ${x.weight_kg} kg${x.description ? `, ${x.description}` : ""}` },
  ];
  const step = (label: string, code: string, onClick: () => void) => (
    <Button size="sm" className="min-h-11" disabled={busy} aria-label={`${label} ${code}`} onClick={onClick}>{label}</Button>
  );

  return (
    <div tabIndex={-1} className="space-y-6 outline-none">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display text-3xl">Hubs</h1>
          <p className="text-sm text-muted">Interstate waybills at your hub. Scan or type the tracking number on the package.</p>
        </div>
        {!!hubs.data?.length && (
          <Field label="Hub" htmlFor="hub">
            <Select id="hub" value={hubId} disabled={busy} onChange={(e) => move(e.target.value)}>
              {hubs.data.map((h) => <option key={h.id} value={h.id}>{h.name} ({h.city_name})</option>)}
            </Select>
          </Field>
        )}
      </div>
      {hubs.isError && hubs.data && <TryingAgain what="The list of hubs" />}
      {!hub ? (
        hubs.data ? <EmptyState title="There are no hubs yet" /> : hubs.isFetching ? <Skeleton className="h-64" />
          : <ErrorState message={hubs.error?.message ?? "Unavailable"} onRetry={() => hubs.refetch()} />
      ) : (
        <>
          {hub.is_sample && <p className="rounded-md bg-accent-soft p-3 text-sm">This is a sample hub (placeholder address and phone) until real hubs are set up.</p>}

          <Card className="space-y-3 p-5">
            <h2 className="font-semibold">Scan a package</h2>
            <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); withTyped((code) => take("receive", code)); }}>
              <div className="min-w-56 flex-1">
                <Field label="Tracking number" htmlFor="scan" error={wrong ? "Tracking numbers look like YCW followed by 8 letters and numbers." : undefined}>
                  <Input ref={field} id="scan" autoComplete="off" readOnly={scan.busy} aria-invalid={wrong || undefined} value={typed} placeholder="YCW…"
                    onChange={(e) => { setWrong(false); setTyped(e.target.value); }} />
                </Field>
              </div>
              <Button type="submit" className="min-h-11" disabled={busy}>Receive here</Button>
              <Button variant="outline" className="min-h-11" disabled={busy} onClick={() => withTyped((code) => take("arrive", code))}>Arrived here</Button>
              <Button variant="outline" className="min-h-11" disabled={busy} onClick={() => withTyped(ask)}>Hand over</Button>
            </form>
            {busy && <Skeleton className="h-20" />}
            <div role="status">{answer && <InView>{"item" in answer ? <Words code={answer.item.tracking_code} stays={isStopped(answer.item)}>{answer.item.label}</Words> : <Load {...answer} />}</InView>}</div>
            {problem && !handing && <InView><NotDone error={problem} /></InView>}
          </Card>

          {board.isError && b && <TryingAgain what="This list" />}
          {!b ? (board.isFetching ? <Skeleton className="h-64" /> : <ErrorState message={board.error?.message ?? "Unavailable"} onRetry={() => board.refetch()} />) : (
            <>
              <Card className="space-y-3 p-5">
                <h2 className="font-semibold">Expected here ({b.expected.length})</h2>
                <DataTable rows={b.expected} rowKey={(x) => x.tracking_code} empty="Nothing expected" columns={[
                  ...base,
                  { key: "s", header: "Sender", render: (x) => <span>{x.sender.name}<span className="block text-xs text-muted">{x.sender.phone}</span></span> },
                  { key: "h", header: "Coming by", render: (x) => (x.first_mile === "pickup" ? "Rider" : "Drop-off") },
                  { key: "a", header: "", pinned: true, render: (x) => step("Receive", x.tracking_code, () => take("receive", x.tracking_code)) },
                ]} />
              </Card>

              <Card className="space-y-3 p-5">
                <h2 className="font-semibold">At this hub, waiting to leave ({b.at_hub.length})</h2>
                <DataTable rows={b.at_hub} rowKey={(x) => x.tracking_code} empty="No packages waiting" columns={[
                  { key: "x", header: "", render: (x) => (
                    <label className="flex size-11 cursor-pointer items-center justify-center">
                      <input type="checkbox" className="size-5 accent-primary" aria-label={`Select ${x.tracking_code}`} disabled={depart.busy} checked={selected.includes(x.tracking_code)} onChange={() => toggle(x.tracking_code)} />
                    </label>
                  ) },
                  ...base,
                  { key: "c", header: "Carrier", render: (x) => x.carrier },
                  { key: "e", header: "Expected", render: (x) => x.eta_text },
                ]} />
                <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); if (ready) send(); }}>
                  <Field label="Carrier trip or manifest number" htmlFor="trip"><Input id="trip" autoComplete="off" value={trip} onChange={(e) => setTrip(e.target.value)} /></Field>
                  <Button type="submit" className="min-h-11" disabled={!ready || busy} loading={depart.busy}>
                    {selected.length ? `Mark ${packages(selected.length)} departed` : "Mark departed"}
                  </Button>
                </form>
              </Card>

              <Card className="space-y-3 p-5">
                <h2 className="font-semibold">On the way here ({b.incoming.length})</h2>
                <DataTable rows={b.incoming} rowKey={(x) => x.tracking_code} empty="Nothing on the way" columns={[
                  ...base,
                  { key: "trip", header: "Trip", render: (x) => x.trip_reference ?? <span className="text-muted">Not known</span> },
                  { key: "m", header: "Then", render: (x) => (x.last_mile === "door" ? "Door delivery" : "Collection") },
                  { key: "a", header: "", pinned: true, render: (x) => step("Arrived", x.tracking_code, () => take("arrive", x.tracking_code)) },
                ]} />
              </Card>

              <Card className="space-y-3 p-5">
                <h2 className="font-semibold">Waiting for collection ({b.for_collection.length})</h2>
                <DataTable rows={b.for_collection} rowKey={(x) => x.tracking_code} empty="No collections waiting" columns={[
                  ...base,
                  { key: "r2", header: "Recipient", render: (x) => <span>{x.recipient.name}<span className="block text-xs text-muted">{x.recipient.phone}</span></span> },
                  { key: "a", header: "", pinned: true, render: (x) => step("Hand over", x.tracking_code, () => ask(x.tracking_code)) },
                ]} />
              </Card>

              <Card className="space-y-3 p-5">
                <h2 className="font-semibold">Out for door delivery ({b.out_for_delivery.length})</h2>
                <DataTable rows={b.out_for_delivery} rowKey={(x) => x.tracking_code} empty="None" columns={[
                  ...base,
                  { key: "r2", header: "Recipient", render: (x) => x.recipient.name },
                  { key: "st", header: "Status", render: (x) => <Badge tone="warning">{x.label}</Badge> },
                ]} />
              </Card>
            </>
          )}
        </>
      )}
      {handing && <HandOver code={handing} step={scan} onClose={() => { if (!scan.busy) scan.clear(); setHanding(null); }} />}
    </div>
  );
}

/** The server's words for where a package is now, and what to do with it. Large: whoever reads them has it in their hands.
 * `stays`: nobody goes on with it for now. */
function Words({ code, stays, role, children }: { code?: string; stays: boolean; role?: "alert"; children: ReactNode }) {
  const Icon = stays ? Hand : PackageCheck;
  return (
    <div role={role} className={cn("flex items-start gap-3 rounded-md border-2 p-4", stays ? "border-warning bg-accent-soft" : "border-secondary bg-secondary-soft")}>
      <Icon className="size-8 shrink-0" aria-hidden="true" />
      <div className="min-w-0 space-y-1">
        {code && <p className="font-mono text-sm font-bold">{code}</p>}
        <p className="break-words font-display text-2xl">{children}</p>
      </div>
    </div>
  );
}

/** Why it was not done. A package that was stopped, or is at another point of its way, is no fault either: the server says which. */
function NotDone({ error }: { error: Error }) {
  return error instanceof ApiError && error.code === "invalid_transition" ? <Words role="alert" stays>{error.message}</Words> : <Refused error={error} />;
}

function Load({ departed, skipped }: Extract<Answer, { departed: unknown }>) {
  return (
    <div className="space-y-2 rounded-md border-2 border-border p-4">
      <p className="font-display text-2xl">{departed.length ? `${packages(departed.length)} departed` : "No package departed"}</p>
      {skipped.length > 0 && (
        <>
          <p className="text-sm font-semibold">These did not go with it:</p>
          <ul className="space-y-1">{skipped.map((s) => <li key={s.tracking_code} className="break-words"><span className="font-mono text-sm font-bold">{s.tracking_code}</span> {s.reason}</li>)}</ul>
        </>
      )}
    </div>
  );
}

function HandOver({ code, step, onClose }: { code: string; step: { run: (what: Scan) => void; busy: boolean; error: Error | null }; onClose: () => void }) {
  const [pin, setPin] = useState("");
  const complete = pin.length === 4;
  return (
    <Dialog title={`Hand over ${code}`} onClose={onClose} footer={
      <DialogButtons onClose={onClose}>
        <Button type="submit" form="hand-over" className={LONG_LABEL} loading={step.busy} disabled={!complete}>Hand it over</Button>
      </DialogButtons>
    }>
      <form id="hand-over" className="space-y-4" onSubmit={(e) => { e.preventDefault(); if (complete) step.run({ kind: "collect", code, pin }); }}>
        <Field label="Collection code" htmlFor="collection-code" hint="4 digits. The sender sees it in their app, and gives it to whoever collects the package.">
          <Input id="collection-code" inputMode="numeric" autoComplete="off" readOnly={step.busy} value={pin} onChange={(e) => setPin(e.target.value.replace(/\D/g, "").slice(0, 4))} />
        </Field>
        {step.error && <NotDone error={step.error} />}
      </form>
    </Dialog>
  );
}
