"use client";

import { Button, Field, Input } from "@gudmeal/ui";
import { useEffect, useRef, useState } from "react";
import { addWayMessage, authErrorMessage, useAuth, type ConfirmCode } from "@/lib/auth";
import { INVALID_PHONE, normaliseNigerianPhone } from "@/lib/contact-phone";
import { useAction } from "@/lib/order-actions";

/** The first text message may still be on its way: another one can be asked for after this long, as in the app. */
const AGAIN_AFTER_MS = 30_000;
const LINK = "font-semibold text-primary underline";

/** +2348031234567 as people write it: "0803 123 4567". */
export const asWritten = (phone: string) => phone.replace(/^\+234(\d{3})(\d{3})(\d{4})$/, "0$1 $2 $3");

/**
 * Signing in with a phone number: the number, then the code from the text message. `onDone`: they are signed in, or (`adding`)
 * the number is another way to sign in to their account.
 */
export function PhoneSignIn({ onDone, adding = false }: { onDone: () => Promise<void> | void; adding?: boolean }) {
  const { sendPhoneCode } = useAuth();
  const holder = useRef<HTMLDivElement>(null);
  const asking = useRef<AbortController | null>(null);
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [sent, setSent] = useState<{ to: string; at: number; again: boolean; check: ConfirmCode } | null>(null);
  useEffect(() => () => asking.current?.abort(), []);

  const send = useAction<ConfirmCode, string>({
    mutationFn: (to) => {
      asking.current = new AbortController();
      return sendPhoneCode(to, holder.current!, asking.current.signal, adding);
    },
    onSuccess: (check, to) => {
      setCode(""); // an older one is worth nothing now
      setSent((before) => ({ to, at: Date.now(), again: before !== null, check }));
    },
  });
  const check = useAction<void, string>({
    mutationFn: async (typed) => {
      await sent!.check(typed);
      await onDone();
    },
  });
  const wait = useSecondsLeft(sent ? sent.at + AGAIN_AFTER_MS : 0);

  const number = normaliseNigerianPhone(phone);
  const [wrong, setWrong] = useState<string>(); // what they typed can't be sent
  const stopped = send.error?.name === "AbortError"; // they did that themselves
  const problem = check.error ?? (stopped ? null : send.error);
  const askAgain = (to: string) => { check.reset(); send.mutate(to); };

  return (
    <div className="space-y-4">
      {!sent ? (
        <form className="space-y-4" noValidate onSubmit={(e) => {
          e.preventDefault();
          setWrong(number ? undefined : INVALID_PHONE);
          if (number) send.mutate(number);
        }}>
          <Field label="Phone number" htmlFor="phone" error={wrong}
            hint={`We send you a text message with a code.${adding ? "" : " You don't need a password."}`}>
            <Input id="phone" type="tel" inputMode="tel" autoComplete="tel" placeholder="0803 000 0000" maxLength={20} autoFocus
              value={phone} disabled={send.isPending} onChange={(e) => setPhone(e.target.value)} />
          </Field>
          <Button type="submit" block size="lg" loading={send.isPending}>{send.isPending ? "Sending…" : "Send code"}</Button>
        </form>
      ) : (
        <form className="space-y-4" noValidate onSubmit={(e) => {
          e.preventDefault();
          setWrong(code.length === 6 ? undefined : "Enter the 6-digit code from the text message");
          if (code.length === 6) check.mutate(code);
        }}>
          <p role="status" className="text-sm">We sent a {sent.again && "new "}code to <strong className="whitespace-nowrap">{asWritten(sent.to)}</strong>.</p>
          <Field label="6-digit code" htmlFor="code" error={wrong}>
            <Input id="code" inputMode="numeric" autoComplete="one-time-code" maxLength={6} autoFocus className="text-center text-lg! font-bold tracking-[0.4em]"
              value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} />
          </Field>
          <Button type="submit" block size="lg" loading={check.isPending}>Verify &amp; continue</Button>
        </form>
      )}
      {problem && (
        <p role="alert" className="text-sm text-danger">{adding ? addWayMessage(problem, "phone") : authErrorMessage(problem, "other")}</p>
      )}
      {sent && (
        <div className="flex flex-col">
          <Button variant="ghost" className="min-h-11" loading={send.isPending} disabled={wait > 0 || check.isPending} onClick={() => askAgain(sent.to)}>
            {wait > 0 ? `Send the code again in 0:${String(wait).padStart(2, "0")}` : "Send the code again"}
          </Button>
          <Button variant="ghost" className="min-h-11" disabled={check.isPending || send.isPending}
            onClick={() => { setSent(null); setCode(""); setWrong(undefined); check.reset(); send.reset(); }}>
            Change the number
          </Button>
        </div>
      )}
      {/* Google may ask them to pick pictures first. A puzzle that is closed never answers. */}
      {send.isPending && <Button block variant="ghost" className="min-h-11" onClick={() => asking.current?.abort()}>Cancel</Button>}
      <div ref={holder} />
      <p className="text-xs text-muted">
        Google&apos;s reCAPTCHA checks that a person is asking. Google&apos;s{" "}
        <a href="https://policies.google.com/privacy" target="_blank" rel="noreferrer" className={LINK}>Privacy Policy</a> and{" "}
        <a href="https://policies.google.com/terms" target="_blank" rel="noreferrer" className={LINK}>Terms of Service</a> apply to that.
      </p>
    </div>
  );
}

/** How many seconds are left until `until`, drawn again every second. */
function useSecondsLeft(until: number): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    setNow(Date.now());
    if (until <= Date.now()) return;
    const clock = setInterval(() => {
      setNow(Date.now());
      if (Date.now() >= until) clearInterval(clock);
    }, 1000);
    return () => clearInterval(clock);
  }, [until]);
  return Math.max(0, Math.ceil((until - now) / 1000));
}
