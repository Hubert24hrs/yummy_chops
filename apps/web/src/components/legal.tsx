import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";
import { BUSINESS, DECISION_NAMES, DECISIONS, EFFECTIVE_FROM, FACT_NAMES, POLICIES, policiesReady } from "@/lib/legal";

// The customer policies (/terms, /refunds, /delivery) share these parts. What only the owner can give or decide comes
// from lib/legal.ts. Until all of it is there and approved, visitors see `PolicyComing` and never a draft.

const link = "font-semibold text-primary";

/** Something still open: marked, so it is never taken for a fact (drafts only). */
function Open({ children }: { children: ReactNode }) {
  return (
    <mark data-placeholder="" className="rounded bg-accent-soft px-1 font-semibold text-text">
      [{children}]
    </mark>
  );
}

/** A business fact, or what is missing. */
function Fact({ name }: { name: keyof typeof FACT_NAMES }) {
  const value = BUSINESS[name];
  return value ? <>{value}</> : <Open>To be added: {FACT_NAMES[name]}</Open>;
}

/** A rule the owner decides, or what it must settle. */
export function Decision({ name }: { name: keyof typeof DECISION_NAMES }) {
  const rule = DECISIONS[name];
  return rule ? <>{rule}</> : <Open>To be decided: {DECISION_NAMES[name]}</Open>;
}

function MailLink() {
  return <a href={`mailto:${BUSINESS.email}`} className={link}>{BUSINESS.email}</a>;
}

/** Who runs Yummy Chops and how to reach us: the business name, address and contacts Paystack asks for. */
export function BusinessDetails() {
  return (
    <ul className="space-y-1">
      <li><strong className="text-text">Business:</strong> {BUSINESS.brand}, run by <Fact name="legalName" /></li>
      <li><strong className="text-text">RC number:</strong> <Fact name="rcNumber" /></li>
      <li><strong className="text-text">Registered address:</strong> <Fact name="address" /></li>
      <li><strong className="text-text">Email:</strong> <MailLink /></li>
      <li><strong className="text-text">Phone:</strong> <Fact name="phone" /></li>
      <li><strong className="text-text">Website:</strong> {BUSINESS.website}</li>
    </ul>
  );
}

export function PolicySection({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section id={id} className="space-y-3">
      <h2 className="font-display text-2xl">{title}</h2>
      <div className="space-y-3 text-sm leading-relaxed text-muted">{children}</div>
    </section>
  );
}

/** The last section of every policy: how to reach us. */
export function ContactSection() {
  return (
    <PolicySection id="contact" title="Contact us">
      <p>
        Questions, complaints or a problem with an order: email <MailLink /> or use <Link href="/support" className={link}>Support</Link> in
        the app or on the website.
      </p>
      <BusinessDetails />
    </PolicySection>
  );
}

/** The drafts, for the owner, the lawyer and developers: on a developer's computer only. */
const showDrafts = () => process.env.NODE_ENV === "development";

/** The page's details for search engines: none of these pages is listed before it is final. */
export function policyMetadata(href: string, title: string, description: string): Metadata {
  return { title, description, alternates: { canonical: href }, ...(policiesReady() ? {} : { robots: { index: false } }) };
}

/** A policy page: title, an introduction, the sections, then links to the other policies. */
export function PolicyPage({ href, title, intro, children }: { href: string; title: string; intro: ReactNode; children: ReactNode }) {
  const ready = policiesReady();
  if (!ready && !showDrafts()) return <PolicyComing title={title} />;
  return (
    <article className="container-page max-w-3xl space-y-8 py-10">
      <header className="space-y-3">
        <h1 className="font-display text-4xl">{title}</h1>
        {ready ? <p className="text-sm text-muted">In effect from {EFFECTIVE_FROM.date}</p> : (
          <aside role="note" aria-label="Draft" className="space-y-1 rounded-2xl border border-warning bg-accent-soft p-4 text-sm leading-relaxed">
            <p className="font-semibold">This is a draft, shown on a developer&apos;s computer only.</p>
            <p>
              It describes how {BUSINESS.brand} works today, for the owner and a lawyer to review. Text in [square
              brackets] is still to be given or decided: apps/web/src/lib/legal.ts has every open point.
            </p>
          </aside>
        )}
        <div className="space-y-3 text-sm leading-relaxed text-muted">{intro}</div>
      </header>
      {children}
      <nav aria-label="Our policies" className="border-t border-border pt-6 text-sm">
        <p className="mb-2 font-semibold">Our policies</p>
        <ul className="flex flex-wrap gap-x-6 gap-y-2">
          {POLICIES.filter((p) => p.href !== href).map((p) => (
            <li key={p.href}><Link href={p.href} className={link}>{p.title}</Link></li>
          ))}
        </ul>
      </nav>
    </article>
  );
}

/** What visitors see until the policies are final: no draft, no gap to read around, and a way to ask. */
function PolicyComing({ title }: { title: string }) {
  return (
    <article className="container-page max-w-3xl space-y-4 py-10 text-sm leading-relaxed text-muted">
      <h1 className="font-display text-4xl text-text">{title}</h1>
      <p>We are finalising this policy. It will be on this page before Yummy Chops opens for orders.</p>
      <p>
        How orders, fees, refunds and deliveries work today is in the <Link href="/help" className={link}>Help centre</Link>, and
        how we handle your data is in our <Link href="/privacy" className={link}>Privacy policy</Link>. Anything
        else? Email <MailLink />.
      </p>
    </article>
  );
}
