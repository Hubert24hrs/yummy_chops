# Yummy Chops: what to do next so we can start

Saved on 17 Nov 2026 to do later. Tick each one off as you go. Checked again on 26 Dec 2026 with the reliable-orders upgrade.
**Everything before the apps can be in Google Play, in order: [PLAY_STORE.md](PLAY_STORE.md).** What live payments still
need is in [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md), "Going live with payments".

- [ ] **Fill in your sheet** with the facts only you know: company, policy rules, prices, licences, shops, riders, team,
  Google Play texts. It is on your computer only (`owner-data/yummy-chops-real-information.xlsx`), never in this public
  repository. Part of it is enough to start: I put in what is there.
- [ ] **Ask about the licences** before opening, with a lawyer: courier licence (NIPOST), delivery bikes in Lagos and
  Enugu, data protection (NDPC). Pharmacies need a licence of their own for the platform (PCN, Electronic Pharmacy
  Regulations 2026). The sheet has a line for each, with whom to ask. Pharmacies stay closed until you open them in the
  Command Centre → Configuration. The wallet is gone, so the Central Bank's question is too.

- [x] **Domain, websites and email (20 Nov).** yummy247.com is yours (Namecheap). The customer website is at
  https://yummy247.com (www goes there too), the partner dashboard at https://partner.yummy247.com and the
  Command Centre at https://admin.yummy247.com, all on Vercel's free Hobby plan. The mailbox
  customercare@yummy247.com is on Zoho Mail's Forever Free plan: read it at https://mail.zoho.com or in the
  Zoho Mail phone app. Details: [DEPLOYMENT.md](DEPLOYMENT.md), sections 5a and 5b.
- [ ] **Send the first test email yourself** from customercare@yummy247.com to your Gmail, and reply to it, to
  check that mail goes both ways.
- [ ] **Turn on two-step sign-in** on Namecheap, Vercel, Zoho and GitHub. Whoever gets into one of these
  accounts controls the websites or the mail.
- [ ] **Before Yummy Chops starts trading, move Vercel to Pro** ($20 per month). Vercel allows the free Hobby
  plan only for personal, non-commercial use.
- [x] **The websites work with the online test server (since 25 Nov).** Shops, sign-in and orders on yummy247.com
  use the API and Yummy on Google Cloud Run (project `yummy-chops-dev`), at Cloud Run's own addresses; the
  addresses api.yummy247.com and assistant.yummy247.com come with production. On 23 Dec shops, menus and the cart
  were checked signed out; online orders and payments were last seen on 26 Nov.
- [ ] **Test on your phone** and tell me what breaks. To pay through Paystack's test mode instead of the pretend
  payment page, start `phone-test-paystack` ([PAYSTACK_TEST_MODE.md](PAYSTACK_TEST_MODE.md); tested 23 Nov).
  QR code page: https://claude.ai/artifact/G8H3KNWTrxetV8iwS7z5Kg. To start the test servers again after a restart,
  see [LOCAL_DEVELOPMENT.md](LOCAL_DEVELOPMENT.md), section 6.
- [ ] **Try the notifications on your phone** with the tester apps of 25 December or later
  ([ADR-0037](adr/0037-phone-notices.md)). Rider app: go online, allow notifications and lock the phone. On the computer,
  with another account, order at yummy247.com from a shop near the phone and pay with the test card. The demo shops accept
  by themselves within about a minute, and then the phone should ring. Then once more with the rider app closed. If it
  stays silent only then, look in the phone's battery settings first: some phones (Tecno, Infinix, itel, Xiaomi) stop a
  closed app completely until it is allowed to start by itself. Customer app: place an order. If its page asks (Android 13
  and later), press "Turn on" and wait a few seconds; Profile should say "Notifications: On". Then close the app: the
  phone should say when the shop accepts the order. A tap opens the order; when the phone had stopped the app in the
  background, sometimes only the app's first page (known). If nothing comes at all, tell me roughly when you tried: the
  server's log says where it stopped.
- [ ] **Activate your Paystack business** (last known in November: not activated). Live payments need it, and so
  do businesses that want their share of each card payment straight away
  ([ADR-0028](adr/0028-business-branches-and-split-payments.md)): in test mode Paystack refused to add their accounts
  ("Sorry, We cannot add subaccount at the moment"). Until then businesses are paid weekly, as before. On the
  `phone-test` server, which has no Paystack key, the whole flow works with pretend banks.
- [ ] **Make one test payment in the online tester app** (Paystack's test card). When the "Return to the Yummy
  Chops app" page shows, wait a minute before going back to the app, and tell me roughly when you paid. I'll check in
  the server's log that Paystack's own confirmation (its webhook) marked it paid: so far the online test payments
  were confirmed by the app asking, and the only webhook that came in was for a payment the server did not know
  (most likely one made from this computer's Paystack test).
  This is the last payment check before live payments.
- [ ] **Publish terms of service, a refund policy, a delivery policy and the business address.** The three pages are
  written and stay hidden until 15 points are filled in: company name, RC number, address, phone, nine rules only you
  can decide, the starting date and your approval after a lawyer has read them. Paystack's merchant terms require them on
  the website (the privacy policy and the customer care email are already there).
- [x] **Google Cloud and Firebase project with billing, and Paystack test keys (25 Nov).** The online test server
  (`yummy-chops-dev`, [DEPLOYMENT.md](DEPLOYMENT.md) section 8) runs the API and Yummy on Cloud Run with Paystack
  test mode; testers download the apps at https://yummy-chops-dev.web.app.
- [x] **Gemini key for Yummy (22 Nov).** A Google AI Studio key, for testing only. It lives in the git-ignored
  `services/agents/.env`.
- [x] **Yummy runs on Vertex AI (25 Nov).** On the online test server Gemini (`gemini-3.5-flash`) is billed to the
  Google Cloud project, keeps customers' chats out of Google's product improvement and needs no key; production
  refuses an AI Studio key. Yummy on this computer uses Vertex AI too (`LLM_BACKEND=vertex` in the git-ignored
  `services/agents/.env`, with your gcloud sign-in). The AI Studio key (its prepaid credit ran out on 25 Nov) is no
  longer used anywhere and can be deleted.
- [x] **Google Maps keys for the online test server.** The API has a server key for addresses and routes (Secret
  Manager, `google-maps-server-key`), and the tester apps an Android key (in the git-ignored `.env.online`).
  Production needs its own restricted keys and a billing budget.
- [ ] **Line up a pilot:** 3–5 restaurants and 5 riders in one area, for example Lekki. Simulated on 22 Nov with
  pretend shops, riders and customers: 30 of 30 orders delivered, no server errors and the money balanced
  ([PILOT_SIMULATION.md](PILOT_SIMULATION.md)).
- [ ] **Confirm the prices set as defaults** (Plus at ₦1,500 for 30 days, fees, points). The sheet lists all of them with
  a calculator, and every one can be changed in the Command Centre → Configuration without a new release. Also arrange
  the legal reviews (privacy notice, terms).
- [ ] **Open Google Play and Apple developer accounts.** Google Play: your organisation account is open; the
  listing waits until you finish changing the apps (11 Dec). Apple: not opened as far as I know. The apps use your
  red chef's-hat icon and the Yummy247 logo (24 Nov, [ADR-0029](adr/0029-new-logo-and-app-icon.md)); the icon
  picture is 1190 pixels, big enough for both stores' listings.
- [ ] **WhatsApp ordering is still off.** When you're ready, it needs a Meta business account, verification and
  approval of Meta's message charges. With one more approved message template it also brings order news.
- [ ] **Choose how people hear from us outside the apps** (reliable-orders upgrade). Each one is built, switched off, and needs an
  account of yours with a provider and its price ([DEPLOYMENT.md](DEPLOYMENT.md), section 4b): text messages for customers
  without our app (Termii), e-mail, and one phone number that connects customer and rider, so neither sees the other's.
- [ ] **Let the shops' browser ring while the page is closed:** Firebase console → Project settings → Cloud Messaging → "Web Push
  certificates" → Generate key pair, and give me the public key ([DEPLOYMENT.md](DEPLOYMENT.md), section 5a). It costs nothing. Until
  then the bell rings only while the shop's page is open.
- [ ] **Look at the new limits and refund rules** in the Command Centre → Configuration, best with the people who will work with
  them: how long a shop may take to answer, when another rider is called, how soon customer care answers, what goes back for which
  reason and who bears it. They start with sensible values and change without a release.
- [ ] **Say who gets the alarms** when somebody is needed and the Command Centre is open nowhere: an e-mail address, and a phone
  that wakes them at night. Setting it up is one command ([DEPLOYMENT.md](DEPLOYMENT.md) §4c).
- [x] **Plus minimum basket** for supermarkets and market shoppers: **₦3,000**, the same as food (decided 22 Nov).
- [ ] **Two more things for Pharmacy, Shop & Groceries and Buy Foodstuff** ([ADR-0025](adr/0025-six-services.md)): the
  commission for these shops (now the platform default; it can be set per shop in the Command Centre), and before real
  pharmacies join: the platform's own PCN licence with a superintendent pharmacist, a contract with each pharmacy and a
  check of its premises licence, and a legal review of selling supplements (NAFDAC registration, no health claims).
  Until then Pharmacy shows "coming soon" on a real server.
