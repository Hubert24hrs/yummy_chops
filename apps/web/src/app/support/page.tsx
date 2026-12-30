"use client";

import { formatWhen, type MyTicket, type SupportContacts } from "@gudmeal/api-client";
import { Badge, Button, ErrorState, Skeleton, cn } from "@gudmeal/ui";
import { useQuery } from "@tanstack/react-query";
import { ChevronRight, Headset, Mail, MessageCircle, Phone } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { GudyArt } from "@/components/illustrations";
import { publicApi, useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { BUSINESS } from "@/lib/legal";
import { useNotices } from "@/lib/notices";
import { isAnswered, written } from "@/lib/requests";

const FAQ = [
  ["How do refunds work?", "If the shop turns your order down, or you cancel while the order still shows “Cancel”, everything you paid goes back to you without you asking. When no rider is found we tell you, and you can cancel and get everything back too. For something missing, wrong or damaged, open the order and press “Report a problem”: our team looks into it and refunds what was affected if they agree. The money goes back the way you paid. If the bank can't tell which account that was, we ask for your bank account on the order's page."],
  ["How do I pay?", "By card, bank transfer or USSD on a secure payment page. Yummy Chops never sees your card details."],
  ["What is the delivery code?", "A 4-digit code in your order. Only give it to the rider once you have your order. For packages, share it with the person receiving it."],
  ["Where do you deliver?", "Lagos and Enugu for now. Choose your area at the top of the page; more cities are coming."],
  ["Is Yummy a real person?", "Yummy is Yummy Chops’ AI assistant. It always asks you to approve before placing an order or creating a payment, and you can ask for a person at any time. It can make mistakes: if an answer is wrong or offensive, press Report under it."],
];

export default function SupportPage() {
  return (
    <div className="container-page max-w-3xl space-y-5 pb-28 pt-6 md:pb-12">
      <div>
        <h1 className="text-4xl font-black tracking-tight">Support</h1>
        <p className="mt-1 text-muted">How can we help?</p>
      </div>

      <Link href="/assistant" className="flex items-center gap-4 rounded-2xl border border-[#F3D7A6] bg-[#FEF1DA] p-4 text-[#2A0D06] hover:border-[#6B2410]">
        <GudyArt blink className="size-14 shrink-0" />
        <div className="flex-1">
          <p className="text-lg font-extrabold text-[#3A0D05]">Chat with Yummy</p>
          <p className="text-sm">Instant answers in English, Pidgin, Igbo, Yoruba or Hausa</p>
        </div>
        <ChevronRight className="size-5 text-[#3A0D05]" aria-hidden="true" />
      </Link>

      <Link href="/support/new" className="flex items-center gap-3 rounded-2xl border border-border p-4 hover:bg-surface-muted">
        <span className="grid size-10 shrink-0 place-items-center rounded-full bg-primary-soft text-primary"><Headset className="size-5" aria-hidden="true" /></span>
        <span className="min-w-0 flex-1">
          <span className="block font-bold">Talk to a person</span>
          <span className="block text-sm text-muted">Tell our team what is wrong, with photos if you like</span>
        </span>
        <ChevronRight className="size-5 shrink-0" aria-hidden="true" />
      </Link>

      <YourRequests />

      <Contacts />

      <section>
        <h2 className="mb-2 text-xl font-extrabold">Frequently asked</h2>
        <div className="divide-y divide-border rounded-2xl border border-border">
          {FAQ.map(([q, a]) => (
            <details key={q}>
              <summary className="cursor-pointer p-4 font-semibold">{q}</summary>
              <p className="-mt-2 px-4 pb-4 text-sm text-muted">{a}</p>
            </details>
          ))}
        </div>
        <p className="mt-1 text-sm"><Link href="/help" className="inline-flex min-h-11 items-center font-semibold text-primary">Fees, privacy and terms →</Link></p>
      </section>
    </div>
  );
}

/** The other ways to reach us. One that is not set up yet comes back empty and shows as "coming soon". */
function Contacts() {
  const config = useQuery({ queryKey: ["public-config"], queryFn: () => publicApi.catalog.publicConfig() });
  if (config.isPending) return <Skeleton className="h-56" />;
  const support = (config.data?.support ?? null) as SupportContacts | null;
  const email = support ? support.email : BUSINESS.email; // the website knows this one by itself
  return (
    <div className="space-y-3">
      {!config.data && (
        <ErrorState message={`Our phone number and WhatsApp are not here yet. ${config.error.message}`} onRetry={() => config.refetch()} />
      )}
      <div className="divide-y divide-border rounded-2xl border border-border">
        {config.data && (
          <>
            <Contact icon={<MessageCircle className="size-5" />} title="WhatsApp" value={support?.whatsapp}
              href={support?.whatsapp ? `https://wa.me/${support.whatsapp.replace(/[^0-9]/g, "")}` : undefined} />
            <Contact icon={<Phone className="size-5" />} title="Call us" value={support?.phone}
              href={support?.phone ? `tel:${support.phone.replace(/\s/g, "")}` : undefined} />
          </>
        )}
        <Contact icon={<Mail className="size-5" />} title="Email" value={email} href={email ? `mailto:${email}` : undefined} />
        {support?.hours && <p className="px-4 py-2 text-xs text-muted">{support.hours}</p>}
      </div>
    </div>
  );
}

function Contact({ icon, title, value, href }: { icon: React.ReactNode; title: string; value?: string; href?: string }) {
  const live = Boolean(value && href);
  const body = (
    <>
      <span className="grid size-10 place-items-center rounded-full bg-surface-muted" aria-hidden="true">{icon}</span>
      <span className="flex-1">
        <span className="block font-bold">{title}</span>
        <span className="text-sm text-muted">{live ? value : "Coming soon. Write to our team here for now."}</span>
      </span>
    </>
  );
  return live && href ? (
    <a href={href} target="_blank" rel="noreferrer" className="flex items-center gap-3 p-4 hover:bg-surface-muted">{body}</a>
  ) : (
    <div className="flex items-center gap-3 p-4 opacity-70" aria-disabled="true">{body}</div>
  );
}

/** What the customer asked our team, the newest first. E-mails about our answers lead here. */
function YourRequests() {
  const { user, guestError, retryGuest, sessionEnded } = useAuth();
  const api = useApi();
  const [all, setAll] = useState(false);
  const requests = useQuery({
    queryKey: ["my-tickets"], queryFn: () => api.support.mine("customer"), enabled: Boolean(user), networkMode: "always",
    refetchOnMount: "always", refetchInterval: 60_000,
  });
  const news = new Set(useNotices(60_000).data?.filter((n) => n.kind === "support" && !n.read_at).map((n) => n.data.ticket_id));
  const list = requests.data;
  const isNew = (t: MyTicket) => news.has(t.id) && isAnswered(t);
  const shown = (list ?? []).filter((t, i) => all || i < 5 || isNew(t)); // an answer that waits is never hidden
  return (
    <section className="space-y-3">
      <h2 className="text-xl font-extrabold">Your requests</h2>
      {!user && sessionEnded ? (
        <p className="rounded-2xl border border-border p-4 text-sm">
          Your sign-in has ended. <Link href="/login?next=%2Fsupport" className="inline-flex min-h-11 items-center font-bold text-primary underline">Sign in again</Link> to see your requests.
        </p>
      ) : !user && guestError ? (
        <ErrorState message="Check your internet connection and try again." onRetry={retryGuest} />
      ) : list ? (
        list.length === 0 ? (
          <p className="rounded-2xl border border-dashed border-border p-4 text-sm text-muted">Nothing yet. What you ask our team, and our answers, show up here.</p>
        ) : (
          <>
            <ul className="divide-y divide-border overflow-hidden rounded-2xl border border-border">
              {shown.map((t) => <li key={t.id}><RequestLink request={t} isNew={isNew(t)} /></li>)}
            </ul>
            {shown.length < list.length && <Button variant="ghost" className="min-h-11" onClick={() => setAll(true)}>Show all {list.length}</Button>}
          </>
        )
      ) : requests.error ? (
        <ErrorState message={requests.error.message} onRetry={() => requests.refetch()} />
      ) : <Skeleton className="h-24" />}
    </section>
  );
}

/** One request with the last thing that was written. `isNew`: we answered, and it was not read yet. */
function RequestLink({ request: t, isNew }: { request: MyTicket; isNew: boolean }) {
  const last = written(t).at(-1);
  return (
    <Link href={`/support/${t.id}`} className={cn("block space-y-1 p-4 text-sm hover:bg-surface-muted", isNew && "bg-primary-soft font-bold")}>
      <span className="flex flex-wrap items-center gap-2">
        <span className="text-base font-bold">{t.category_label ?? "Your request"}</span>
        {t.status_label && <Badge tone={t.can?.reply === false ? "neutral" : "info"}>{t.status_label}</Badge>}
        {isNew && <Badge tone="danger">New answer</Badge>}
      </span>
      <span className="line-clamp-2 break-words">{last ? `${last.from === "customer" ? "You" : "Our team"}: ${last.text}` : t.description}</span>
      <span className="block text-xs font-normal text-muted">
        {[t.reference, t.order_code && `Order #${t.order_code}`, formatWhen(t.updated_at)].filter(Boolean).join(" · ")}
      </span>
    </Link>
  );
}
