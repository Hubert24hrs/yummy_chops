"use client";

import type { Emergency } from "@gudmeal/api-client";
import { Button } from "@gudmeal/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { MapPin, Phone, Siren } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef } from "react";
import { useApi } from "@/lib/api";
import { soundAlarm } from "@/lib/alarm";

const EVERY_MS = 10_000;

function age(seconds: number): string {
  if (seconds < 90) return `${seconds} seconds ago`;
  if (seconds < 90 * 60) return `${Math.round(seconds / 60)} minutes ago`;
  return `${Math.round(seconds / 3600)} hours ago`;
}

/** Riders' emergency alerts, on top of every Command Centre page until they are dealt with. */
export function EmergencyBanner() {
  const api = useApi();
  // Also while the tab is in the background: that is when the sound matters most.
  const alerts = useQuery({
    queryKey: ["emergencies"], queryFn: () => api.admin.emergencies(), refetchInterval: EVERY_MS, refetchIntervalInBackground: true,
  });
  const waiting = (alerts.data ?? []).filter((a) => a.status !== "in_progress").length;
  const checked = alerts.dataUpdatedAt;

  useEffect(() => {
    if (waiting > 0) soundAlarm(); // again at every check, until someone takes it
  }, [waiting, checked]);

  const title = useRef<string | null>(null);
  useEffect(() => {
    if (waiting > 0) {
      title.current ??= document.title;
      document.title = `EMERGENCY (${waiting}) · ${title.current}`;
    } else if (title.current !== null) {
      document.title = title.current;
      title.current = null;
    }
  }, [waiting]);

  if (alerts.isError) {
    return <p role="status" className="mb-4 rounded-md bg-accent-soft p-3 text-sm">Emergency alerts can&apos;t be checked right now. Trying again…</p>;
  }
  if (!alerts.data?.length) return null;
  return <div className="mb-4 space-y-3">{alerts.data.map((a) => <Alert key={a.id} alert={a} />)}</div>;
}

function Alert({ alert }: { alert: Emergency }) {
  const api = useApi();
  const qc = useQueryClient();
  const answer = useMutation({
    mutationFn: (body: { status: string; resolution: string }) => api.admin.resolveTicket(alert.id, body),
    onSettled: () => { qc.invalidateQueries({ queryKey: ["emergencies"] }); qc.invalidateQueries({ queryKey: ["tickets"] }); },
  });
  const taken = alert.status === "in_progress";
  const { rider, location, location_age_seconds: seconds } = alert;
  const old = seconds === null || seconds > 120;
  return (
    <section role="alert" className={`space-y-2 rounded-lg border-2 border-danger p-4 ${taken ? "bg-surface" : "bg-danger text-white"}`}>
      <p className="flex flex-wrap items-center gap-2 text-lg font-extrabold">
        <Siren className="size-6" aria-hidden="true" />
        {taken ? "Being handled:" : "RIDER EMERGENCY:"} {rider.name ?? "Rider"}
        <span className="text-sm font-normal">{new Date(alert.created_at).toLocaleTimeString("en-NG", { hour: "2-digit", minute: "2-digit" })}</span>
      </p>
      <p>{alert.description}</p>
      <p className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm font-semibold">
        {rider.phone ? <a className="flex items-center gap-1 underline" href={`tel:${rider.phone}`}><Phone className="size-4" aria-hidden="true" /> Call {rider.phone}</a> : <span>No phone number on file</span>}
        {location ? (
          <span>
            <a className="inline-flex items-center gap-1 underline" target="_blank" rel="noreferrer"
              href={`https://www.google.com/maps/search/?api=1&query=${location.lat},${location.lng}`}><MapPin className="size-4" aria-hidden="true" /> See on the map</a>{" "}
            ({seconds === null ? "time unknown" : age(seconds)}{old ? ": may have moved" : ""})
          </span>
        ) : <span>Position unknown: ask the rider</span>}
        {alert.order_id && <Link className="underline" href={`/orders/${alert.order_id}`}>Order they are on</Link>}
      </p>
      <div className="flex flex-wrap items-center gap-2">
        {!taken && (
          <Button size="sm" variant="outline" className="bg-surface text-text" loading={answer.isPending}
            onClick={() => answer.mutate({ status: "in_progress", resolution: "We have your alert and are calling you now." })}>I&apos;m on it</Button>
        )}
        {taken && (
          <Button size="sm" variant="outline" loading={answer.isPending}
            onClick={() => answer.mutate({ status: "resolved", resolution: "This alert is closed. Send a new one if you need help again." })}>The rider is safe</Button>
        )}
        {answer.error && <span className="text-sm">{(answer.error as Error).message}</span>}
      </div>
    </section>
  );
}
