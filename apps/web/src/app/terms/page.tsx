import Link from "next/link";
import { BusinessDetails, ContactSection, Decision, PolicyPage, PolicySection, policyMetadata } from "@/components/legal";
import { currentFees } from "@/lib/fees";

/** The fees come from the settings, which change rarely. */
export const revalidate = 3600;

export const metadata = policyMetadata("/terms", "Terms of Service",
  "The terms for ordering food, medicines, beauty products, groceries and foodstuff and for sending packages with Yummy Chops in Lagos and Enugu.");

const link = "font-semibold text-primary";

export default async function TermsPage() {
  const fees = await currentFees();
  return (
    <PolicyPage
      href="/terms"
      title="Terms of Service"
      intro={
        <>
          <p>
            These terms are the agreement between you and Yummy Chops when you use our website (yummy247.com) or the
            Yummy Chops app to order from shops or to send packages. Our <Link href="/refunds" className={link}>Refund and cancellation policy</Link>,
            our <Link href="/delivery" className={link}>Delivery policy</Link> and our <Link href="/privacy" className={link}>Privacy policy</Link> are
            part of these terms.
          </p>
          <p>These terms are for customers. Shops and riders who work on Yummy Chops will have terms of their own.</p>
        </>
      }
    >
      <PolicySection id="who-we-are" title="Who we are">
        <p>
          Yummy Chops is a delivery platform in Nigeria, run by the business below. In these terms &ldquo;Yummy
          Chops&rdquo;, &ldquo;we&rdquo; and &ldquo;us&rdquo; mean that business, and &ldquo;you&rdquo; means the person
          using Yummy Chops.
        </p>
        <BusinessDetails />
      </PolicySection>

      <PolicySection id="the-service" title="What Yummy Chops does">
        <p>
          Through Yummy Chops you can order from independent partner shops: restaurants (Order Food), pharmacies
          (Pharmacy), beauty and skin care shops (Beauty &amp; Skin Care), supermarkets and stores (Shop &amp; Groceries),
          and market shoppers who buy foodstuff for you at the market (Buy Foodstuff). You can also send packages within
          Lagos or Enugu and, on the routes that are open when you book, to other cities by interstate waybill.
        </p>
        <p>
          The shop you order from prepares or packs your order and is responsible for what it sells: the products, their
          description, ingredients, quality and packing. Yummy Chops runs the website and the app, takes your payment
          through our payment providers, and arranges the delivery with a rider. Our team checks every rider&apos;s ID
          card before they can deliver.
        </p>
        <p>
          Yummy, our AI assistant, can suggest meals, search menus and prepare an order for you. It asks for your approval
          before it confirms an order, and you pay on the usual secure payment page. Yummy can make mistakes: check the
          items and the price before you approve.
        </p>
        <p>We serve Lagos and Enugu. A shop delivers anywhere in its own city.</p>
      </PolicySection>

      <PolicySection id="account" title="Your account">
        <ul className="list-disc space-y-1 pl-5">
          <li>
            You can sign in with your phone number, your email address, or your Google or Apple account. If you use Yummy
            Chops without signing in, we create a guest account so your cart and orders work; you can save it later.
          </li>
          <li>Give us true details. Every delivery needs a phone number the rider can call.</li>
          <li>
            Keep your sign-in to yourself. Tell us straight away if you think someone else has used your account.
          </li>
          <li>
            Yummy Chops is not for children under 13 (see our <Link href="/privacy" className={link}>Privacy policy</Link>).{" "}
            <Decision name="minimumAge" />
          </li>
          <li>
            You can delete your account at any time: <Link href="/delete-account" className={link}>how account deletion works</Link>.
          </li>
        </ul>
      </PolicySection>

      <PolicySection id="orders" title="Orders">
        <ul className="list-disc space-y-1 pl-5">
          <li>
            Each shop sets the prices of its products. Before you pay, the checkout shows every item, every fee and the
            total. The total you approve is exactly what you pay. If a price changes before you pay, you see the new
            total first.
          </li>
          <li>
            When your payment is confirmed, the order goes to the shop, which accepts or declines it. If the shop declines
            it or does not confirm it in time, the order is cancelled and refunded in full automatically.
          </li>
          <li>
            A cart with items from several shops becomes one order per shop, paid with one payment. Each order is
            accepted, cancelled and refunded on its own.
          </li>
          <li>
            You can order for as soon as possible, or schedule an order from 30 minutes to 7 days ahead, for a time the
            shop is open. You pay for a scheduled order when you place it, and it goes to the shop in time to be ready.
          </li>
          <li>
            A note on an item (for example &ldquo;less pepper&rdquo;) is a request to the shop, which does its best to
            follow it.
          </li>
          <li>
            <strong className="text-text">Allergies:</strong> if you save your allergies in your account, we leave dishes
            that list them out of the meals Yummy suggests, and warn you when one is in your cart. This depends on what
            each shop has listed, and kitchens may handle allergens, so we cannot promise that a dish is free of one. If
            you are not sure, ask us or the shop before you order.
          </li>
          <li>
            How to cancel an order, and what you get back, is in our <Link href="/refunds" className={link}>Refund and cancellation policy</Link>.
          </li>
        </ul>
      </PolicySection>

      <PolicySection id="fees" title="Fees and VAT">
        <p>
          Besides the price of the products, an order can include the fees below. Each one is shown on its own line
          before you pay, and the amounts shown there are the ones that apply.
        </p>
        <ul className="list-disc space-y-1 pl-5">
          <li><strong className="text-text">Delivery fee:</strong> based on the distance from the shop to you. It can be higher at times of high demand and for long trips across the city.</li>
          <li><strong className="text-text">Service fee:</strong> a percentage of the price of the items, with a lowest and a highest amount.</li>
          <li><strong className="text-text">Small-order fee:</strong> on delivery orders below a minimum.</li>
          <li><strong className="text-text">Packages within a city:</strong> a delivery fee based on the size and the distance, and a booking fee.</li>
          <li><strong className="text-text">Interstate waybills:</strong> a fee for the trip between cities, priced by route, size and weight; fees for a home pickup and a door delivery if you choose them; and a booking fee.</li>
          <li><strong className="text-text">VAT:</strong> added to our fees and shown on its own line. Product prices are set by the shops and include VAT where it applies.</li>
        </ul>
        {fees && <p><strong className="text-text">The current amounts for orders from shops:</strong> {fees}</p>}
        <p>Yummy Chops Plus members pay no delivery fee on qualifying orders and a lower service fee (see below). Vouchers reduce the total as shown at checkout.</p>
      </PolicySection>

      <PolicySection id="paying" title="Paying">
        <ul className="list-disc space-y-1 pl-5">
          <li>
            You pay by card, bank transfer or USSD on the secure payment page of our payment provider, Paystack (or
            Flutterwave if Paystack is not available): for orders, packages, group orders and Yummy Chops Plus alike.
          </li>
          <li>We never see your card number, PIN or one-time codes, and we will never ask you for them.</li>
          <li>
            An order that is not paid within 30 minutes is cancelled. A payment that arrives after that, or a second
            payment for an order that is already paid, is refunded in full automatically.
          </li>
        </ul>
      </PolicySection>

      <PolicySection id="plus" title="Yummy Chops Plus">
        <ul className="list-disc space-y-1 pl-5">
          <li>
            Plus is a membership with free delivery above a minimum order and a lower service fee on orders from shops
            (not on packages), and double Yummy points on every completed order. The price (VAT included), the length of
            a period and the benefits are shown on the Plus page before you join.
          </li>
          <li>
            You pay one period at a time. Nothing is charged by itself: we remind you once before the period ends, and you
            renew by paying again.
          </li>
          <li>You can pay for the next period during the last 7 days of the current one, or join again later on the Plus page.</li>
          <li>If you do not renew, your benefits stop at the end of the period you paid for. We do not refund part of a period.</li>
        </ul>
      </PolicySection>

      <PolicySection id="rewards" title="Vouchers, Yummy points and referrals">
        <ul className="list-disc space-y-1 pl-5">
          <li>You earn Yummy points on completed orders and can turn them into personal vouchers. Referral rewards are vouchers too.</li>
          <li>Points, vouchers and referral rewards have no cash value: they cannot be exchanged for money or given to someone else.</li>
          <li>Each voucher shows its conditions (for example a minimum order and an end date). A refund after an order is completed takes back the points it earned, in proportion.</li>
          <li>We may cancel points, vouchers or rewards gained by fraud or abuse, for example with fake accounts.</li>
        </ul>
      </PolicySection>

      <PolicySection id="pharmacy" title="Pharmacy products">
        <p>
          Pharmacies on Yummy Chops sell over-the-counter products only. Prescription-only medicines are not shown or
          sold; for those, take your prescription to a pharmacy. We check each pharmacy&apos;s premises licence from the
          Pharmacists Council of Nigeria before it can sell on Yummy Chops.
        </p>
        <p>
          Read the label and the leaflet before you use a medicine, and ask a pharmacist or a doctor if you are not sure.
          Nothing on Yummy Chops, including what Yummy says, is medical advice.
        </p>
      </PolicySection>

      <PolicySection id="packages" title="Sending packages">
        <ul className="list-disc space-y-1 pl-5">
          <li>
            You are the sender: describe the package truthfully, pack it securely, choose the right size, and give
            correct addresses and the names and phone numbers of the people the rider meets.
          </li>
          <li>
            Do not send anything illegal or dangerous.{" "}
            <Decision name="prohibitedItems" />
          </li>
          <li>
            If a package is lost or damaged while we carry it, tell us as soon as you can.{" "}
            <Decision name="lostOrDamaged" />
          </li>
        </ul>
      </PolicySection>

      <PolicySection id="fair-use" title="Using Yummy Chops fairly">
        <ul className="list-disc space-y-1 pl-5">
          <li>Do not misuse Yummy Chops: no fraud, fake orders, cards that are not yours, abuse of vouchers or referrals, or attempts to break or overload our systems.</li>
          <li>Treat riders, shop staff and our team with respect.</li>
          <li>Reviews must be honest and about your own order. We may remove reviews that are abusive or unlawful.</li>
          <li>
            We may refuse an order, or suspend or close an account that breaks these terms or that we reasonably believe
            is involved in fraud. Where we can, we tell you why.
          </li>
        </ul>
      </PolicySection>

      <PolicySection id="responsibility" title="Our responsibility to you">
        <p>
          We take reasonable care in running Yummy Chops and arranging deliveries. If something goes wrong with an order,
          our <Link href="/refunds" className={link}>Refund and cancellation policy</Link> says how we put it right.
        </p>
        <p>
          We are not responsible for delays or failures caused by events outside our reasonable control, such as extreme
          weather, flooding, road closures, unrest, or outages of networks, power or payment providers.
        </p>
        <p>
          <Decision name="liabilityLimit" />
        </p>
        <p>
          Nothing in these terms takes away rights you have under Nigerian law, including the Federal Competition and
          Consumer Protection Act 2018.
        </p>
      </PolicySection>

      <PolicySection id="changes" title="Changes to these terms">
        <p>
          We may change these terms when our service or the law changes. This page shows the date of the latest version,
          and we tell you in the app before an important change applies to you. An order follows the terms that applied
          when you placed it.
        </p>
      </PolicySection>

      <PolicySection id="disputes" title="Complaints, disputes and the law">
        <p>If you have a complaint, contact us first (details below) and we will try to put it right quickly.</p>
        <p>
          These terms are governed by the laws of the Federal Republic of Nigeria.{" "}
          <Decision name="courts" />
        </p>
      </PolicySection>

      <ContactSection />
    </PolicyPage>
  );
}
