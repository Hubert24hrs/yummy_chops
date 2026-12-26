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
          <strong className="text-text">Riders and shops:</strong> we close these accounts for you, so we can pay what we owe you first. In
          the Yummy Chops Rider app, open <strong className="text-text">Your account</strong> at the top right and choose <strong className="text-text">Close my
          account</strong>. Shops, write to us at the email address above. Then we erase your details, for riders also your
          bank account and what you sent us to check who you are.
        </p>
      </section>

      <section className="space-y-3">
        <h2 className="font-display text-2xl">When you have to wait a little</h2>
        <p className="text-muted">An account cannot be deleted while something is still open:</p>
        <ul className="list-disc space-y-1 pl-5 text-muted">
          <li>an order that is not finished yet, or a group order you are in;</li>
          <li>a refund that has not reached you: afterwards nobody could say where the money should go;</li>
          <li>a payment page you opened in the last two hours, because the payment may still arrive;</li>
          <li>a request to ride or to sell with us that we are still looking at.</li>
        </ul>
        <p className="text-muted">
          You then read what it is and what to do, and nothing is erased yet. Once it is finished you can delete your account.
        </p>
      </section>

      <section className="space-y-3">
        <h2 className="font-display text-2xl">What we erase</h2>
        <ul className="list-disc space-y-1 pl-5 text-muted">
          <li>Your sign-in account (phone, email, Google or Apple sign-in), so you cannot sign in to it again.</li>
          <li>Your profile: name, phone number, email, food preferences, allergies, favourite shops and what you chose about notices.</li>
          <li>Your saved delivery addresses.</li>
          <li>Your phones&apos; addresses for push notifications, and the notices we sent you.</li>
          <li>Receipts you saved under &ldquo;My receipts&rdquo;.</li>
          <li>Your conversations with Yummy, our AI assistant.</li>
          <li>Everything you wrote to our team, the photos you sent with it and your rating. If a request is still open, we close it.</li>
          <li>The photo a rider took at your door, if there is one.</li>
          <li>
            On your past orders and group orders: your name, phone number, street, instructions, notes and allergies. On
            packages you sent, also the names, phone numbers and streets of both sides.
          </li>
          <li>The connection to your WhatsApp number, if you made one.</li>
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
            <strong className="text-text">Orders, payments and refunds</strong>, without your name,
            phone number or street (where an order went is kept to about 1 km). Nigerian tax and accounting law
            requires us to keep these records, usually for six years, after which they are deleted.
          </li>
          <li>
            <strong className="text-text">A record that the account was deleted</strong>, what our team and the shop
            wrote about your requests, and your reviews, for as long as needed to handle disputes and meet our legal
            duties. We take your name, your streets and every phone number and e-mail address out of them.
          </li>
          <li>
            <strong className="text-text">A block, if we had to block the account</strong>, until we lift it: why we
            blocked it, without your name, and scrambled marks of the phone number and e-mail address. The marks let us
            recognise the same number or address when it is used again, and nobody can read it from them.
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
