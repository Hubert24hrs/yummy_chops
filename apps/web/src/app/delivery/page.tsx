import Link from "next/link";
import { ContactSection, Decision, PolicyPage, PolicySection, policyMetadata } from "@/components/legal";
import { currentRules } from "@/lib/rules";

/** The amounts come from the settings, which change rarely. */
export const revalidate = 3600;

export const metadata = policyMetadata("/delivery", "Delivery policy",
  "Where Yummy Chops delivers in Lagos and Enugu, how long it takes, what it costs, how handover works and what happens when a delivery goes wrong.");

const link = "font-semibold text-primary";

export default async function DeliveryPage() {
  const now = await currentRules();
  return (
    <PolicyPage
      href="/delivery"
      title="Delivery policy"
      intro={
        <p>
          This policy explains where and how we deliver orders from shops and packages, what delivery costs and what you
          need to do to receive them. It is part of our <Link href="/terms" className={link}>Terms of Service</Link>.
        </p>
      }
    >
      <PolicySection id="where" title="Where we deliver">
        <ul className="list-disc space-y-1 pl-5">
          <li>We deliver in Lagos and Enugu. A shop delivers anywhere in its own city.</li>
          <li><strong className="text-text">Packages</strong> go within one city, with the pickup and the drop-off up to 40 km apart.</li>
          <li>
            <strong className="text-text">Interstate waybills</strong> go between Lagos, Enugu and other cities. A rider
            collects the package from the sender, or the sender drops it at a hub; a partner carrier takes it between
            cities; then a rider delivers it to the door in Lagos or Enugu, or the recipient collects it at a hub. The
            cities, hubs and options that are open are shown when you book.
          </li>
        </ul>
      </PolicySection>

      <PolicySection id="times" title="Delivery times">
        <ul className="list-disc space-y-1 pl-5">
          <li>
            Before you pay we show an estimated delivery time, based on the shop&apos;s preparation time and the
            rider&apos;s journey. It is an estimate, not a promise: traffic, weather and busy kitchens can make it longer.
            You can follow your order live in the app or on the website.
          </li>
          <li>
            Shops take orders while they are open. You can also schedule an order, from 30 minutes to 7 days ahead, for a
            time the shop is open; we send it to the shop in time to be ready.
          </li>
          <li>
            For a package, we look for a rider as soon as you pay, or shortly before the pickup time you chose. Scheduled
            pickups can be booked from 30 minutes to 7 days ahead, between 7am and 9pm.
          </li>
          <li>
            An interstate waybill shows the expected delivery dates when you book. A package that reaches the hub after
            the day&apos;s cut-off leaves with the next departure.
          </li>
        </ul>
      </PolicySection>

      <PolicySection id="cost" title="What delivery costs">
        <ul className="list-disc space-y-1 pl-5">
          <li>
            The delivery fee depends on the distance from the shop to you and is shown before you pay. Delivery orders
            below a minimum have a small-order fee, and Yummy Chops Plus members get free delivery on qualifying orders.
          </li>
          <li>In a cart with items from several shops, each shop&apos;s order has its own delivery fee.</li>
          <li>A package is priced by its size and the distance; an interstate waybill by the route, the size and the weight. Each booking shows its price before you pay.</li>
          <li>
            VAT is added to our fees. Every fee is explained in our <Link href="/terms#fees" className={link}>Terms of Service</Link>.
          </li>
        </ul>
      </PolicySection>

      <PolicySection id="receiving" title="Receiving your order">
        <ul className="list-disc space-y-1 pl-5">
          <li>Every delivery needs a phone number the rider can call. Check the map pin and add delivery instructions, so the rider finds you.</li>
          <li>
            Your order shows a 4-digit <strong className="text-text">delivery code</strong>. Give it to the rider only
            when you have your order in your hands: the code confirms the delivery. We will never ask you for it by
            phone. A cart from several shops has one code for all its orders. After 5 wrong tries the code locks; contact
            us if that happens.
          </li>
          <li>
            <strong className="text-text">Pay on delivery:</strong> pay the rider the amount shown on your order, in cash,
            before you give the code. Have the exact amount ready if you can.
          </li>
          <li>
            Check your order when it arrives. If something is missing, wrong or damaged, tell us within 48 hours (see our{" "}
            <Link href="/refunds#problems" className={link}>Refund and cancellation policy</Link>).
          </li>
          <li>The rider sees your name, address, map pin, instructions and phone number only for your delivery (see our <Link href="/privacy" className={link}>Privacy policy</Link>).</li>
        </ul>
      </PolicySection>

      <PolicySection id="not-delivered" title="If an order cannot be delivered">
        <ul className="list-disc space-y-1 pl-5">
          <li>
            If we or the shop cannot complete a delivery (for example, if no rider is available), our team cancels the
            order and you get back everything you paid.
          </li>
          <li>If you refuse to pay cash at the door, the order is cancelled and we may turn pay on delivery off for your account.</li>
          <li>
            <Decision name="failedDelivery" />
          </li>
        </ul>
      </PolicySection>

      <PolicySection id="pickup" title="Collecting an order yourself">
        <ul className="list-disc space-y-1 pl-5">
          <li>
            At checkout you can choose <strong className="text-text">Pickup</strong> and collect the order at the shop:
            there is no delivery fee or small-order fee. Show the shop your pickup code to collect it. Pay on delivery is
            not offered for pickup orders.
          </li>
          <li>
            <Decision name="uncollectedPickup" />
          </li>
        </ul>
      </PolicySection>

      <PolicySection id="packages" title="Packages and waybills">
        <ul className="list-disc space-y-1 pl-5">
          <li>
            Pack the package securely and describe it truthfully; what may not be sent is in our{" "}
            <Link href="/terms#packages" className={link}>Terms of Service</Link>. Small, medium and large packages are
            priced differently, and the size and weight limits are shown when you book.
          </li>
          <li>
            The sender sees the package&apos;s delivery code (for a waybill collected at a hub, a collection code) and
            passes it to the recipient, who gives it to the rider, or shows it at the hub, to receive the package.
          </li>
          <li>
            Every interstate waybill has a tracking number that anyone can follow on our{" "}
            <Link href="/track" className={link}>Track a package</Link> page, without signing in.
          </li>
          <li>
            If you sell things, the rider can collect the price from the recipient in cash for
            you{now.cashCollectionMax ? ` (currently up to ${now.cashCollectionMax} per package)` : ""}; the money is credited to you when the package is delivered.
          </li>
        </ul>
      </PolicySection>

      <ContactSection />
    </PolicyPage>
  );
}
