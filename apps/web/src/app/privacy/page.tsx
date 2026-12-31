import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";

export const metadata: Metadata = {
  title: "Privacy policy",
  description: "What personal data Yummy Chops collects, why, who it is shared with, how long it is kept and your rights.",
  alternates: { canonical: "/privacy" },
};

const CARE = "customercare@yummy247.com";
const UPDATED = "26 December 2026";

function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section id={id} className="space-y-3">
      <h2 className="font-display text-2xl">{title}</h2>
      <div className="space-y-3 text-sm leading-relaxed text-muted">{children}</div>
    </section>
  );
}

export default function PrivacyPage() {
  return (
    <article className="container-page max-w-3xl space-y-8 py-10">
      <header className="space-y-2">
        <h1 className="font-display text-4xl">Privacy policy</h1>
        <p className="text-sm text-muted">Last updated {UPDATED}</p>
        <p className="text-sm leading-relaxed text-muted">
          Yummy Chops (yummy247.com) lets you order food, medicine, beauty products, groceries and foodstuff from shops,
          and send packages, in Nigeria. This policy explains, in plain English, what personal data we collect when you
          use our website and our apps (the Yummy Chops app for customers, the rider app and the partner dashboard for
          shops), why we collect it, who we share it with, how long we keep it and what you can do about it. We handle
          personal data under the Nigeria Data Protection Act 2023 (NDPA) and the rules of the Nigeria Data Protection
          Commission.
        </p>
        <p className="text-sm text-muted">
          Questions or requests: <a href={`mailto:${CARE}`} className="font-semibold text-primary">{CARE}</a>
        </p>
      </header>

      <Section id="what-we-collect" title="What we collect">
        <p><strong className="text-text">Your account.</strong> When you sign in we use Firebase Authentication (by Google). Depending on how you sign in we receive your phone number, your email address, or your Google or Apple account name and email. If you use the website without signing in, we create a guest account so your cart and orders work; it holds no name or contact details until you save it.</p>
        <p><strong className="text-text">Your profile.</strong> Your name, the food preferences and allergies you choose to tell us, your favourite shops, which news you want to get and how, and whether we may suggest shops and meals from your orders and preferences.</p>
        <p><strong className="text-text">Delivery addresses and location.</strong> The addresses you save or type at checkout, the contact phone number for the rider, delivery instructions, and the map pin of where to deliver. If you press &ldquo;Use my location&rdquo;, your device&apos;s GPS position is used to find your address; we only ask for it when you press the button.</p>
        <p><strong className="text-text">Orders.</strong> What you ordered, from which shop, prices, fees, the delivery address, the rider who delivered it, the times of each step and reviews you leave. For packages and waybills we also keep the sender&apos;s and recipient&apos;s names, phone numbers and addresses you give us.</p>
        <p><strong className="text-text">A photo at the door.</strong> When your rider hands your order to somebody else, for example a neighbour or the gateman, they may take a photo of what they handed over. It helps when somebody asks later where the order is.</p>
        <p><strong className="text-text">What you write to our team.</strong> When you report a problem or ask for help: your words, up to four photos you add, which items it is about, our answers, and how you rate our help.</p>
        <p><strong className="text-text">Payments.</strong> Card, bank transfer and USSD payments are made on the secure page of our payment providers, Paystack (and Flutterwave if Paystack is unavailable). We never see or store your card number, PIN or one-time codes. We keep the payment reference, amount, status and method, and your refunds. If a refund cannot go back the way you paid, we ask you for your bank account: the full account number goes to the payment provider, and we keep only the name of the bank and the last four digits.</p>
        <p><strong className="text-text">Your devices.</strong> If you allow notifications, the installation ID that Firebase gives our app on your phone. It is the address your push notifications are sent to. When you sign out or delete your account we no longer link it to you, and we forget it when you open the app after turning notifications off. While you use our app without signing in, it belongs to your guest account. We also keep the notices we sent you, so you can read them again in the app and on the website.</p>
        <p><strong className="text-text">Chats with Yummy.</strong> When you chat with Yummy, our AI assistant, we keep your messages, its replies and the actions it took (such as searching menus or placing an order you approved) so the conversation can continue. Yummy runs on Google&apos;s Gemini models through Google Cloud Vertex AI. If you link WhatsApp, messages you send us there are handled the same way. If you report one of Yummy&apos;s answers, our team reads that answer and the question before it.</p>
        <p><strong className="text-text">Riders.</strong> If you ride with Yummy Chops, we also collect your home address, your city and your kind of vehicle when you sign up, and one ID card to check who you are (KYC): which kind it is (National ID card or NIN slip, driver&apos;s licence, voter&apos;s card or international passport) and a photo of it. While you are online and on a delivery, the rider app shares your live location with us, including when the app is in the background, so we can offer you jobs nearby and show the customer where their delivery is. If you press Emergency, your location goes to our team so they can send help. We also keep how your deliveries went (the jobs you took, turned down or gave back, and whether they were on time), your earnings, your withdrawals and the bank account they are paid into.</p>
        <p><strong className="text-text">Shops.</strong> If you run a shop on Yummy Chops, we collect the business&apos;s name, address, phone and email, the owner&apos;s and staff&apos;s accounts, menus and the photos you upload, and the bank account for payouts (we show only the last four digits back).</p>
        <p><strong className="text-text">On your own device.</strong> The website and the app remember a few things there, so that you do not have to say them twice: for example that you are signed in, your cart, where you want your orders, and the contact number for the rider. What you type at checkout stays in that tab of your browser until you have paid, sign out or close it.</p>
        <p><strong className="text-text">Technical data.</strong> Our servers log requests (time, address, app version and errors) to keep the service running and secure, and our website and apps use Firebase App Check to confirm that requests really come from them. When you sign in on the website with your phone number, Google&apos;s reCAPTCHA checks that a person is asking.</p>
      </Section>

      <Section id="why" title="Why we use it">
        <ul className="list-disc space-y-1 pl-5">
          <li>To take, pay for, prepare and deliver your orders, and to give refunds (this is needed to provide the service you asked for).</li>
          <li>To show you shops that deliver to you, delivery fees and arrival times, using Google Maps Platform.</li>
          <li>To keep you updated about your orders, your money and your requests (riders: about jobs and payouts). This news always reaches you in the app and on the website. Under Notices in your account you choose whether your phone also tells you about points and Plus, and, once we offer them, whether we may use e-mail, text messages or WhatsApp.</li>
          <li>To help you when something went wrong, and to settle it fairly: this is what your words, your photos and the photo at the door are for.</li>
          <li>To keep the food you told us you are allergic to out of the meals we suggest, and to warn you when it is in your cart.</li>
          <li>To prevent fraud and abuse, keep accounts safe and check riders&apos; identity (our legitimate interest and our legal duties).</li>
          <li>To keep accounting and tax records (a legal obligation).</li>
          <li>To suggest shops and meals from what you ordered before, your favourites and your preferences. You can switch this off in your account at any time, under Food preferences.</li>
        </ul>
        <p>We do not sell your personal data.</p>
      </Section>

      <Section id="sharing" title="Who we share it with">
        <ul className="list-disc space-y-1 pl-5">
          <li><strong className="text-text">The shop</strong> you order from sees your order, your notes, your name and, for delivery, the area you are in. It does not see your phone number, your street or your exact pin. It also sees the allergies you write at checkout and, when it offers you something else for a dish that is sold out, whether you told us that you are allergic to what is in it. When you report something missing, wrong or damaged, the shop reads what it was and can tell our team its side, but it does not get your photos.</li>
          <li><strong className="text-text">The rider</strong> who delivers your order sees your name, delivery address, pin, instructions and the contact phone number while they bring it, and afterwards only your first name and the area. You see your rider&apos;s name and vehicle and, only while they have your order, their phone number and where they are.</li>
          <li><strong className="text-text">Your friends</strong> in a group order see your name, what you chose with your notes, and whether your share is paid.</li>
          <li><strong className="text-text">Our team</strong> sees what you wrote to us with your photos, and a photo at the door, to help you. Besides them, only you can open the photos you sent, and only you and that rider the photo at the door.</li>
          <li><strong className="text-text">Payment providers</strong> (Paystack, and Flutterwave as a backup) process your payments and refunds.</li>
          <li><strong className="text-text">Google</strong> hosts our service: Google Cloud and Firebase (sign-in, database, file storage, notifications, App Check and reCAPTCHA), Vertex AI for Yummy, and Google Maps Platform for addresses, maps and routes. Some of these services may process data outside Nigeria; we rely on the safeguards in Google&apos;s data processing terms.</li>
          <li><strong className="text-text">Meta (WhatsApp)</strong>, only if you choose to talk to us or to get news on WhatsApp.</li>
          <li><strong className="text-text">The companies that carry our e-mails and text messages</strong> get the message and the address or number it goes to, nothing else about you.</li>
          <li><strong className="text-text">Authorities</strong>, when the law requires it, for example a court order or a tax authority&apos;s request.</li>
        </ul>
      </Section>

      <Section id="retention" title="How long we keep it">
        <ul className="list-disc space-y-1 pl-5">
          <li>Your profile, saved addresses, favourites, the choices you made about notices and the notices we sent you: until you delete your account.</li>
          <li>What you wrote to our team, your photos and your rating: until you delete your account. Our answers and what was decided stay as long as needed to settle disputes; after you delete your account, without your name and how to reach you.</li>
          <li>A photo at the door: 60 days, or until you delete your account if that is sooner.</li>
          <li>Your phone&apos;s address for push notifications: until you sign out, delete your account, or open the app after turning notifications off. After you sign out, the Yummy Chops app goes on as a guest: while notifications are on, that guest account has the address.</li>
          <li>Chats with Yummy: until you delete the conversation or your account.</li>
          <li>Orders, payments, refunds and our accounting records: for as long as Nigerian tax and accounting law requires (usually six years). When you delete your account we remove your name, phone number, street, instructions, notes and allergies from these records.</li>
          <li>Riders&apos; KYC documents: while the rider works with us and afterwards only as long as needed for legal claims and checks.</li>
          <li>Records of who did what on the platform (audit records): as long as needed to settle disputes and meet our legal duties.</li>
          <li>If we had to block an account: until we lift the block, also after the account is deleted. What stays then is why we blocked it, without your name, and scrambled marks of the phone number and e-mail address. The marks let us recognise the same number or address when it is used again, and nobody can read it from them.</li>
          <li>Server logs: a short time, for running and securing the service.</li>
        </ul>
      </Section>

      <Section id="rights" title="Your rights">
        <p>Under the NDPA you can ask to see, correct or delete your personal data, ask us to stop or limit some uses, withdraw consent you gave, and get a copy of your data in a format you can reuse.</p>
        <ul className="list-disc space-y-1 pl-5">
          <li><strong className="text-text">Get a copy:</strong> sign in on the website, open Account and press &ldquo;Download my data&rdquo;.</li>
          <li><strong className="text-text">Correct:</strong> change your name, preferences and addresses in your account, or write to us.</li>
          <li><strong className="text-text">Delete your account:</strong> in the app, Profile → Delete my account; on the website, Account → Delete my account; in the rider app, the menu → Close my account; or email us. <Link href="/delete-account" className="font-semibold text-primary">How account deletion works</Link>.</li>
          <li><strong className="text-text">Switch off:</strong> in your account, suggestions from your orders and preferences (under Food preferences) and the news you do not need (under Notices).</li>
        </ul>
        <p>Email <a href={`mailto:${CARE}`} className="font-semibold text-primary">{CARE}</a> for anything else. We will answer within the time the law sets. If you are not happy with our answer you can complain to the Nigeria Data Protection Commission.</p>
      </Section>

      <Section id="security" title="Security">
        <p>Data travels encrypted (HTTPS). Access inside Yummy Chops is limited to the people who need it for their work, and sensitive actions are recorded. No system is perfectly secure; if a breach affects you we will tell you and the regulator as the law requires.</p>
      </Section>

      <Section id="children" title="Children">
        <p>Yummy Chops is not for children under 13, and we do not knowingly collect their data. If you believe a child under 13 has an account, email us and we will delete it.</p>
      </Section>

      <Section id="changes" title="Changes and contact">
        <p>We will update this page when what we collect or how we use it changes, and tell you in the app when a change is important.</p>
        <p>Yummy Chops, Nigeria. Email: <a href={`mailto:${CARE}`} className="font-semibold text-primary">{CARE}</a></p>
      </Section>
    </article>
  );
}
