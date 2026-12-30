import { ChevronDown } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { currentFees } from "@/lib/fees";
import { POLICIES, policiesReady } from "@/lib/legal";

/** The fees come from the settings, which change rarely. */
export const revalidate = 3600;

export const metadata: Metadata = { title: "Help centre", description: "Answers about fees, payments, refunds, delivery codes and your data." };

/** For when the settings can't be read: the same, without the rates. */
const FEES = "Delivery fees depend on distance and are shown before you pay. A service fee applies, plus a fee on small delivery orders, and VAT on these fees. The total you approve is exactly what you pay.";

const FAQ = [
  ["How do I pay?", "By card, bank transfer or USSD on a secure payment page. We send your order once your payment is confirmed."],
  ["Is my payment safe?", "Payments are processed on a secure page by our payment partners. Yummy Chops never sees your card details and will never ask for your PIN or OTP."],
  ["What if the shop can't fulfil my order?", "If the shop turns your order down or doesn't confirm it in time, everything you paid goes back to you without you asking. If only something in it is sold out, nothing is replaced without your yes: you can take what the shop offers instead, leave it out, or cancel the order. What you don't get is refunded."],
  ["Can I cancel?", "Yes, while the order still shows “Cancel”: an order from a shop until the shop accepts it, a package until a rider takes it. If we find no rider for a long time we tell you, and you can cancel then too. Each time you get back everything you paid. After that, open the order and press “Report a problem”."],
  ["What is the delivery code?", "A 4-digit code shown on your order. Give it to the rider only when you have your order: it confirms the delivery. If you collect the order yourself, show the shop your pickup code."],
  ["Something was missing or wrong", "Open the order and press “Report a problem” within 48 hours, with photos if you like. Our team looks into it, and you find the answer under Support. Approved refunds go back the way you paid."],
  ["When do I get my refund?", "You can follow it on the order's page. Your bank can take up to 10 working days to show the money. If the bank can't tell which account you paid from, we ask you there for your bank account and send it to that one."],
];

export default async function HelpPage() {
  const fees = await currentFees();
  return (
    <div className="container-page max-w-3xl space-y-8 py-10">
      <h1 className="font-display text-4xl">Help centre</h1>
      <div className="divide-y divide-border rounded-lg border border-border bg-surface">
        {[["How are fees calculated?", fees ?? FEES], ...FAQ].map(([q, a]) => (
          <details key={q} className="group">
            <summary className="flex cursor-pointer list-none items-center justify-between gap-3 p-5 font-semibold marker:hidden">
              {q}<ChevronDown className="size-5 shrink-0 text-muted transition-transform group-open:rotate-180" aria-hidden="true" />
            </summary>
            <p className="-mt-3 px-5 pb-5 text-sm text-muted">{a}</p>
          </details>
        ))}
      </div>
      <section id="privacy" className="space-y-2 text-sm text-muted">
        <h2 className="font-display text-2xl text-text">Privacy</h2>
        <p>We process your data under the Nigeria Data Protection Act 2023 to deliver orders, prevent fraud and suggest what you may like. In your account you can switch the suggestions off, download your data or <Link href="/delete-account" className="font-semibold text-primary">delete your account</Link>. Read the full <Link href="/privacy" className="font-semibold text-primary">privacy policy</Link>.</p>
      </section>
      <section id="terms" className="space-y-2 text-sm text-muted">
        <h2 className="font-display text-2xl text-text">Terms</h2>
        <p>
          Orders are prepared by independent partner restaurants and shops. Prices include VAT where
          applicable.{policiesReady() ? " Read our:" : " Our full terms will be here before we open for orders."}
        </p>
        {policiesReady() && (
          <ul className="list-disc pl-5">
            {POLICIES.filter((p) => p.href !== "/privacy").map((p) => (
              <li key={p.href}><Link href={p.href} className="inline-flex min-h-11 items-center font-semibold text-primary">{p.title}</Link></li>
            ))}
          </ul>
        )}
      </section>
      <p className="text-sm">
        Still stuck? <Link href="/assistant" className="font-semibold text-primary">Ask Yummy</Link>, our AI assistant, or{" "}
        <Link href="/support/new" className="font-semibold text-primary">write to our team</Link>.
      </p>
    </div>
  );
}
