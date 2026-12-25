import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { DeletedNotice } from "./deleted-notice";

export const metadata: Metadata = {
  title: "Delete your Yummy Chops account",
  description: "How to delete your Yummy Chops account in the app, on the website or by email, what is erased and what is kept.",
  alternates: { canonical: "/delete-account" },
};

const CARE = "customercare@yummy247.com";

export default function DeleteAccountPage() {
  return (
    <article className="container-page max-w-3xl space-y-8 py-10 text-sm leading-relaxed">
      <Suspense><DeletedNotice /></Suspense>
      <header className="space-y-2">
        <h1 className="font-display text-4xl">Delete your Yummy Chops account</h1>
        <p className="text-muted">
          You can delete your Yummy Chops account and the personal data that goes with it at any time, for free. Here is
          how, and what happens to your data.
        </p>
      </header>

      <section className="space-y-3">
        <h2 className="font-display text-2xl">How to delete your account</h2>
        <ol className="list-decimal space-y-2 pl-5 text-muted">
          <li><strong className="text-text">In the Yummy Chops app:</strong> open <strong className="text-text">Profile</strong>, press <strong className="text-text">Delete my account</strong> and confirm.</li>
          <li><strong className="text-text">On the website:</strong> <Link href="/login?next=/account" className="font-semibold text-primary">sign in</Link>, open <strong className="text-text">Account</strong>, press <strong className="text-text">Delete my account</strong> and confirm.</li>
          <li><strong className="text-text">By email:</strong> write to <a href={`mailto:${CARE}?subject=Delete%20my%20account`} className="font-semibold text-primary">{CARE}</a> from the email address or with the phone number on your account, and ask us to delete it. We will confirm it is you before we do.</li>
        </ol>
        <p className="text-muted">
          Before you go: an order that is still on its way must be delivered, completed or cancelled first, and money left
          in your Yummy Chops wallet must be spent (or email us and we will pay it back).
        </p>
        <p className="text-muted">
          <strong className="text-text">Riders and shops:</strong> we close these accounts for you, so we can pay what we owe you first. In
          the Yummy Chops Rider app, open <strong className="text-text">Your account</strong> at the top right and choose <strong className="text-text">Close my
          account</strong>. Shops, write to us at the email address above. Then we erase your details, for riders also your NIN,
          bank account, photos and guarantors.
        </p>
      </section>

      <section className="space-y-3">
        <h2 className="font-display text-2xl">What we erase</h2>
        <ul className="list-disc space-y-1 pl-5 text-muted">
          <li>Your sign-in account (phone, email, Google or Apple sign-in), so you cannot sign in to it again.</li>
          <li>Your profile: name, phone number, email, food preferences, allergies and favourite shops.</li>
          <li>Your saved delivery addresses.</li>
          <li>Your phones&apos; addresses for push notifications, and the notifications we sent you.</li>
          <li>Receipts you saved under &ldquo;My receipts&rdquo;.</li>
          <li>Your conversations with Yummy, our AI assistant.</li>
          <li>Your name, phone number and street address on your past orders and group orders.</li>
        </ul>
        <p className="text-muted">
          This happens straight away when you confirm. The app on your phone then goes on as a guest: while notifications
          are on, a new guest account gets your phone&apos;s address for them.
        </p>
      </section>

      <section className="space-y-3">
        <h2 className="font-display text-2xl">What we keep, and for how long</h2>
        <ul className="list-disc space-y-1 pl-5 text-muted">
          <li>
            <strong className="text-text">Orders, payments, refunds and wallet transactions</strong>, without your name,
            phone number or street address (the delivery area is kept to about 1 km). Nigerian tax and accounting law
            requires us to keep these records, usually for six years, after which they are deleted.
          </li>
          <li>
            <strong className="text-text">A record that the account was deleted</strong>, and records of support tickets
            and reviews, for as long as needed to handle disputes and meet our legal duties.
          </li>
        </ul>
      </section>

      <p className="text-muted">
        Read our <Link href="/privacy" className="font-semibold text-primary">privacy policy</Link> for everything we
        collect and your other rights, or email <a href={`mailto:${CARE}`} className="font-semibold text-primary">{CARE}</a>.
      </p>
    </article>
  );
}
