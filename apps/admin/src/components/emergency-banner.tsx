"use client";

import { formatTime, type Emergency } from "@gudmeal/api-client";
import { Button } from "@gudmeal/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { MapPin, Phone, Siren, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef } from "react";
import { AlertCard, useAlerts } from "@/components/alerts";
import { TryingAgain } from "@/components/trying-again";
import { useApi } from "@/lib/api";
import { soundAlarm } from "@/lib/alarm";
import { KEEPS_ASKING } from "@/lib/asking";
import { useCan, useMe } from "@/lib/can";
import { useStep } from "@/lib/step";

const EVERY_MS = 10_000;
/** So many alerts are shown in the banner; the overview has all of them. */
const MOST = 3;

function age(seconds: number): string {
  if (seconds < 90) return `${seconds} seconds ago`;
  if (seconds < 90 * 60) return `${Math.round(seconds / 60)} minutes ago`;
  return `${Math.round(seconds / 3600)} hours ago`;
}

/** Riders' emergencies until they are dealt with, and high and urgent alerts until somebody is on them: on top of every
 * Command Centre page, for those whose role lets them help. */
export function EmergencyBanner() {
  const api = useApi();
  const me = useMe();
  const can = useCan();
  const path = usePathname();
  // Also while the tab is in the background: that is when the sound matters most.
  const emergencies = useQuery({
    queryKey: ["emergencies"], queryFn: () => api.admin.emergencies(), enabled: can("support:manage"), refetchInterval: EVERY_MS, ...KEEPS_ASKING,
  });
  const alerts = useAlerts();
  const waiting = (emergencies.data ?? []).filter((a) => a.status !== "in_progress").length;
  const checked = emergencies.dataUpdatedAt;
  const pressing = (alerts.data?.items ?? []).filter((a) => a.priority !== "normal" && a.status !== "in_progress");
  const now = pressing.map((a) => `${a.id} ${a.priority}`).join("\n");

  const announced = useRef<string[]>([]);
  useEffect(() => {
    const alarms = now.split("\n").filter(Boolean);
    const news = alarms.some((alarm) => !announced.current.includes(alarm));
    announced.current = alarms;
    // An emergency: again at every check, until someone takes it. An alert: once, and once more when it gets urgent.
    if (waiting > 0 || news) soundAlarm();
  }, [waiting, checked, now]);

  const count = waiting ? `EMERGENCY (${waiting})` : pressing.length ? `ALERT (${pressing.length})` : null;
  useEffect(() => {
    if (!count) return;
    const title = document.title;
    document.title = `${count} · ${title}`;
    return () => { document.title = title; };
  }, [count, path]); // Next.js writes the title again with every page

  return (
    <>
      {me.isError && !me.data && <TryingAgain what="Your access" />}
      {emergencies.isError && <TryingAgain what="Emergency alerts" />}
      {alerts.isError && <TryingAgain what="Alerts about orders and payments" />}
      {!!emergencies.data?.length && <div className="mb-4 space-y-3">{emergencies.data.map((a) => <RiderEmergency key={a.id} alert={a} />)}</div>}
      {pressing.length > 0 && path !== "/" && ( // the overview has the whole list
        <section aria-label="Urgent alerts" className="mb-4 space-y-2 rounded-lg border-2 border-danger bg-surface p-3">
          <p role="alert" className="flex items-center gap-2 font-semibold text-danger">
            <TriangleAlert className="size-5 shrink-0" aria-hidden="true" />
            {pressing.length === 1 ? "An alert needs somebody now" : `${pressing.length} alerts need somebody now`}
          </p>
          {pressing.slice(0, MOST).map((a) => <AlertCard key={a.id} alert={a} />)}
          {pressing.length > MOST && <Link href="/" className="inline-flex min-h-11 items-center text-sm font-semibold underline">See all alerts</Link>}
        </section>
      )}
    </>
  );
}

function RiderEmergency({ alert }: { alert: Emergency }) {
  const api = useApi();
  const qc = useQueryClient();
  const answer = useStep((body: { status: string; resolution: string }) => api.admin.resolveTicket(alert.id, body), () => {
    void qc.invalidateQueries({ queryKey: ["tickets"] });
    return qc.invalidateQueries({ queryKey: ["emergencies"] });
  });
  const taken = alert.status === "in_progress";
  const { rider, location, location_age_seconds: seconds } = alert;
  const old = seconds === null || seconds > 120;
  return (
    <section role="alert" className={`space-y-2 break-words rounded-lg border-2 border-danger p-4 ${taken ? "bg-surface" : "bg-danger text-white"}`}>
      <p className="flex flex-wrap items-center gap-2 text-lg font-extrabold">
        <Siren className="size-6" aria-hidden="true" />
        {taken ? "Being handled:" : "RIDER EMERGENCY:"} {rider.name ?? "Rider"}
        <span className="text-sm font-normal">{formatTime(alert.created_at)}</span>
      </p>
      <p>{alert.description}</p>
      <p className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm font-semibold">
        {rider.phone ? <a className="flex min-h-11 items-center gap-1 underline" href={`tel:${rider.phone}`}><Phone className="size-4" aria-hidden="true" /> Call {rider.phone}</a> : <span>No phone number on file</span>}
        {location ? (
          <span>
            <a className="inline-flex min-h-11 items-center gap-1 underline" target="_blank" rel="noreferrer"
              href={`https://www.google.com/maps/search/?api=1&query=${location.lat},${location.lng}`}><MapPin className="size-4" aria-hidden="true" /> See on the map</a>{" "}
            ({seconds === null ? "time unknown" : age(seconds)}{old ? ": may have moved" : ""})
          </span>
        ) : <span>Position unknown: ask the rider</span>}
        {alert.order_id && <Link className="inline-flex min-h-11 items-center underline" href={`/orders/${alert.order_id}`}>Order they are on</Link>}
      </p>
      <div className="flex flex-wrap items-center gap-2">
        {!taken && (
          <Button variant="outline" className="min-h-11 bg-surface text-text" loading={answer.busy}
            onClick={() => answer.run({ status: "in_progress", resolution: "We have your alert and are calling you now." })}>I&apos;m on it</Button>
        )}
        {taken && (
          <Button variant="outline" className="min-h-11" loading={answer.busy}
            onClick={() => answer.run({ status: "resolved", resolution: "This alert is closed. Send a new one if you need help again." })}>The rider is safe</Button>
        )}
        {answer.error && <span className="text-sm">{answer.error.message}</span>}
      </div>
    </section>
  );
}
