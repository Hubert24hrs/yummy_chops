import Link from "next/link";
import { ContactSection, Decision, PolicyPage, PolicySection, policyMetadata } from "@/components/legal";

export const metadata = policyMetadata("/refunds", "Refund and cancellation policy",
  "When you can cancel a Yummy Chops order or package, when you get your money back, how much, and where the refund goes.");

const link = "font-semibold text-primary";

/** When the app and the website let a customer cancel, and what comes back (OrderService.cancel_by_customer). */
const CANCELLING: [what: string, until: string, refund: string][] = [
  ["An order you have not paid for yet", "Any time", "Nothing to refund. An unpaid order is cancelled by itself after 30 minutes."],
  ["A paid order from a shop (food, pharmacy, beauty, groceries, foodstuff)", "Until the shop accepts it", "Everything you paid, automatically"],
  ["A pay-on-delivery order", "Until the shop accepts it", "Nothing to refund: you have not paid"],
  ["A package within the city", "Until a rider is assigned to it", "Everything you paid, automatically"],
  ["An interstate waybill", "Until a rider is assigned to collect it, or until you drop it off at the hub", "Everything you paid, automatically"],
  ["Yummy Chops Plus", "Any time: turn off auto-renew", "No refund for the current period; your benefits last until it ends"],
];

export default function RefundsPage() {
  return (
    <PolicyPage
      href="/refunds"
      title="Refund and cancellation policy"
      intro={
        <p>
          This policy explains when you can cancel, what happens when a shop cannot fulfil your order or something goes
          wrong, and how refunds reach you. It is part of our <Link href="/terms" className={link}>Terms of Service</Link>.
        </p>
      }
    >
      <PolicySection id="in-short" title="In short">
        <ul className="list-disc space-y-1 pl-5">
          <li>
            When an order is cancelled before it is delivered, you get back everything you paid: the products, the
            delivery fee, the service fee, the small-order fee and the VAT. We never charge a cancellation fee.
          </li>
          <li>If something is missing or wrong with a delivered order, report it within 48 hours: we review every report and refund what was affected if we agree.</li>
          <li>
            Card, bank transfer and USSD payments are refunded the way you paid, or into your Yummy Chops wallet straight
            away if you turn on instant refunds. Wallet and cash payments are refunded into your wallet.
          </li>
        </ul>
      </PolicySection>

      <PolicySection id="cancelling" title="Cancelling an order or a package">
        <p>You can cancel on the order&apos;s page in the app or on the website, or by contacting us:</p>
        {/* A table from the sm breakpoint; on phones each row stacks, with its labels, so no column is cut off. */}
        <div className="rounded-2xl border border-border">
          <table className="block w-full text-left text-sm sm:table">
            <thead className="hidden bg-surface-muted text-text sm:table-header-group">
              <tr>
                <th scope="col" className="p-3 font-semibold">What</th>
                <th scope="col" className="p-3 font-semibold">You can cancel</th>
                <th scope="col" className="p-3 font-semibold">What you get back</th>
              </tr>
            </thead>
            <tbody className="block divide-y divide-border sm:table-row-group">
              {CANCELLING.map(([what, until, refund]) => (
                <tr key={what} className="block space-y-1 p-3 sm:table-row sm:space-y-0 sm:p-0">
                  <th scope="row" className="block font-medium text-text sm:table-cell sm:p-3">{what}</th>
                  <td className="block sm:table-cell sm:p-3"><span className="font-semibold text-text sm:hidden">You can cancel: </span>{until}</td>
                  <td className="block sm:table-cell sm:p-3"><span className="font-semibold text-text sm:hidden">You get back: </span>{refund}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p>
          After that, the shop has started on your order or a rider is on the way, so the app no longer offers to cancel.
          Contact us: if we cancel the order before it is delivered, you get back everything you paid.
        </p>
        <p>A cart with items from several shops is one order per shop: each one is cancelled and refunded on its own.</p>
      </PolicySection>

      <PolicySection id="shop-cannot" title="When a shop cannot fulfil your order">
        <p>
          If a shop declines your order, cancels it after accepting it, or does not confirm it in time (currently 8
          minutes), the order is cancelled. If you paid, you get back everything you paid, automatically: you do not need
          to ask.
        </p>
      </PolicySection>

      <PolicySection id="payment-problems" title="Late, double and group payments">
        <ul className="list-disc space-y-1 pl-5">
          <li>If your payment arrives after an unpaid order was cancelled, it is refunded in full automatically.</li>
          <li>If you pay twice for the same order (for example on two payment pages, or by card after paying from your wallet), the extra payment is refunded in full automatically.</li>
          <li>If friends pay their own shares of a group order and the order is not fully paid in time, it is cancelled and every share that was paid is refunded in full automatically.</li>
        </ul>
      </PolicySection>

      <PolicySection id="problems" title="Something missing, wrong or damaged">
        <ul className="list-disc space-y-1 pl-5">
          <li>
            Tell us within 48 hours of delivery: open the order and press &ldquo;Report an issue&rdquo; on the website or
            &ldquo;Report a problem&rdquo; in the app, or email us. Say what was missing, wrong or damaged; we may ask for
            a photo. Our answer appears in Support, under your tickets.
          </li>
          <li>
            Our support team reviews every report. If we agree, we refund the items affected, or the whole order if all
            of it was affected (for example if it never arrived). Our finance team approves each of these refunds before
            it is paid.
          </li>
          <li>A refund after delivery takes back the Yummy points the order earned, in proportion.</li>
        </ul>
      </PolicySection>

      <PolicySection id="returns" title="Returns">
        <p>
          You cannot return items through the app or the website today. If an item is wrong, damaged, past its expiry
          date or not as described, report it as described above.
        </p>
        <p>
          <Decision name="returns" />
        </p>
      </PolicySection>

      <PolicySection id="where-refunds-go" title="Where your refund goes">
        <ul className="list-disc space-y-1 pl-5">
          <li>
            <strong className="text-text">Card, bank transfer and USSD payments</strong> are refunded through our
            payment provider (Paystack, or Flutterwave) to the card or account you paid with. Your bank decides how
            quickly the money shows; it can take some days.{" "}
            <Decision name="refundTiming" />
          </li>
          <li>
            <strong className="text-text">Instant refunds to your wallet:</strong> turn on instant refunds on the Wallet
            page of the website or the Wallet screen of the app, and refunds of card payments go into your Yummy Chops
            wallet straight away instead.
          </li>
          <li><strong className="text-text">Wallet payments and pay-on-delivery (cash) orders</strong> are refunded into your wallet, straight away.</li>
          <li>
            <strong className="text-text">Group orders paid in shares:</strong> each person&apos;s part goes back to the
            person who paid it, in proportion to what they paid, in the same way.
          </li>
          <li>If you used a voucher on an order that is cancelled, or refunded in full before it was completed, you get the voucher back.</li>
          <li>
            Money in your wallet cannot be withdrawn. If you close your account, email us and we will pay back what is
            left (see our <Link href="/terms#wallet" className={link}>Terms of Service</Link>).
          </li>
        </ul>
      </PolicySection>

      <ContactSection />
    </PolicyPage>
  );
}
