# Yummy Chops — status report (2026-12-26)

**Bottom line:** the core marketplace, payments/ledger, dispatch, AI agents, three web apps and two Flutter
apps are implemented and tested locally. On 2026-11-15 the owner chose a multi-service direction (see
[ROADMAP.md](ROADMAP.md#multi-service-expansion-owner-decisions-of-2026-11-15)); **phase 1 of it is done**: a
Glovo-style redesign of the customer app and website (since 2026-11-18 in the Yummy Chops logo's red, chocolate brown and orange-gold, [ADR-0022](adr/0022-brand.md)), six services since 2026-11-21 ([ADR-0025](adr/0025-six-services.md)): **Order
Food**, **Pharmacy**, **Beauty & Skin Care**, **Shop & Groceries**, **Buy Foodstuff** and **Package
Delivery** (instant and scheduled), **Lagos and Enugu**, and **Yummy**, the AI assistant (five languages, offline
mode). **Payments**: everything is paid in the app or on the website by card, bank transfer or USSD
([ADR-0038](adr/0038-everything-paid-in-the-app.md)), with **Flutterwave** as the backup gateway; phase 2's wallet, pay on
delivery and cash for sellers were taken out again on 25 December 2026. **Phase 3 is done**: the **interstate waybill** between Lagos, Enugu, Abuja and Port Harcourt. It covers home
pickup or hub drop-off, line haul by partner carriers, door delivery or hub collection, public tracking
numbers and a hub console ([ADR-0015](adr/0015-interstate-waybill.md)). Its hubs and carriers are **sample
data** until real partners sign. **Phase 4 is done**:

- **Yummy Chops Plus**: free delivery from ₦3,000, half-price service fees and double points, for ₦1,500 per
  30 days, renewed by paying again after a reminder
- **Yummy points and referrals**, paid out as vouchers only, never cash
- **group orders with split bill**

See [ADR-0016](adr/0016-plus-rewards-group-orders.md). Prices and rewards are product defaults for the
owner to confirm. **Phase 5 is built and tested against a local WhatsApp sandbox**: customers link their
WhatsApp number with a one-time code, then chat with Yummy to order, approve with Yes/No buttons, pay on the
secure payment page, share a location and track orders ([ADR-0017](adr/0017-assistant-on-whatsapp.md)).
Switching it on needs the owner's Meta WhatsApp Business account, number and keys, and approval of Meta's
messaging charges. **Google Maps Platform** is integrated ([ADR-0014](adr/0014-google-maps-platform.md), setup and costs in
[GOOGLE_MAPS.md](GOOGLE_MAPS.md)): address search with exact pins, road-distance delivery fees, private live
rider tracking, nearby maps, kitchen pins, an operations map and Yummy "near me" answers. **An online test server runs
since 2026-11-25** (API and Yummy on Google Cloud, Paystack test mode, Yummy on Gemini, real sign-in) behind the three
yummy247.com websites and the tester apps, with invented shops. **It is not open to the public yet**: what is missing is
in [PLAY_STORE.md](PLAY_STORE.md) and [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md).

## Platform audit (24–25 December 2026)

The whole platform was read, tested and corrected: server, Yummy, three websites, two apps, release scripts and
documents. What changed for people:

- **Orders and money**: orders for later reach the shop in time; a refund the bank refuses is followed up instead of
  being shown as paid; riders withdraw only to a bank account they saved and the bank confirmed; shop statements cover
  finished days only.
- **Riders**: an Emergency button that alarms the whole team with the rider's position; one trip no longer waits for a
  late shop; clear reasons when a step is refused; the app now asks for permission to show its "You're online" notice,
  which Android 13 and later hide without it (still to be confirmed on a phone).
- **Customers**: allergies saved in the profile are respected by Yummy and warned about at checkout; a forgotten
  password can be reset; package and group deliveries go to the exact address with a phone number to call; an answer
  from Yummy can be reported.
- **The team**: switches that really open and close a service (today: pharmacies;
  [ADR-0036](adr/0036-switches-and-audit-rules.md)); every price, promo codes and each shop's commission can be changed
  in the Command Centre; everyone sees only the pages of their role.
- **Nothing invented on a real server**: production starts without demo shops, routes, phone numbers or delivery
  promises, and the first day was rehearsed from an empty database. The policy pages stay hidden until the company's
  facts and the lawyer's approval are in `apps/web/src/lib/legal.ts`.

Totals are in "What has been tested". The rules the audit chose are in [API.md](API.md), "Rules since the platform
audit". Online since 25 December 2026: the test server, the three websites and the tester apps. Since 26 December they are at the version
in which everything is paid in the app and riders verify with one ID card ([ADR-0038](adr/0038-everything-paid-in-the-app.md),
[ADR-0039](adr/0039-riders-one-id-card.md)).

## Reliable orders (25 to 30 December 2026)

The owner asked for an upgrade against what people complain about most with food delivery: orders nobody answers, riders who never
come, missing or wrong food, refunds that never arrive. What became of each of its 368 points is in
[UPGRADE_REPORT.md](UPGRADE_REPORT.md), the 19 situations that had to be tested are in [UPGRADE_CHECKLIST.md](UPGRADE_CHECKLIST.md).
In short:

- **No order is forgotten.** Every step has a time. When it passes, the shop is reminded, another rider is called, the customer is
  told, and our team gets an alert that stays until the matter is solved ([ADR-0040](adr/0040-reliable-orders.md)).
- **Sold out after the order:** the shop says so for one thing and may offer another; nothing is replaced without the customer's
  yes ([ADR-0046](adr/0046-sold-out-after-the-order.md)).
- **Refunds by rule:** the reason decides what goes back and who bears it, two people look at it after a delivery, the customer sees
  each step, and every night our books are compared with the payment provider's ([ADR-0041](adr/0041-refund-rules-and-daily-check.md)).
- **Help:** a report names the dishes, may have photos, gets a number and an answer in time
  ([ADR-0042](adr/0042-support-requests.md)).
- **Records** of shops and riders that people can check ([ADR-0043](adr/0043-shop-and-rider-records.md)), **news** that is not lost
  ([ADR-0044](adr/0044-reaching-people.md)), and **choosing food**: search, filters, favourites, addresses with a gate
  ([ADR-0045](adr/0045-choosing-food.md)).

It is not online yet. Text messages, e-mail, news by WhatsApp and calls through one number are built as connections and switched
off: each needs an account of the owner's, and none has been tried with a real one.

## Notifications on phones (25 December 2026, [ADR-0037](adr/0037-phone-notices.md))

- **Riders**: a new job rings with its own sound, also with the phone locked or the app closed (except on phones that stop
  closed apps completely to save battery). A tap opens the offer. When nobody with the app open can take a job, an online
  rider who closed it within the last hour is asked.
- **Customers**: order news (accepted, on the way, delivered, refunds), group orders, points and answers from
  customer care. A tap opens the right page (only the app's first page when Android had stopped the app meanwhile). The app
  asks on the page of the first order, and Profile has a switch.
- **A phone belongs to whoever is signed in on it**: signing out stops the notifications and takes them off the phone.

Online since 25 December 2026. Google accepted the first notification for the owner's phone; that it showed on the
screen is still to be confirmed.

## What has been built

| Area | Contents |
|---|---|
| Architecture | System/data/security/AI docs, 46 ADRs (ADR-0040 to 0046: reliable orders; ADR-0038: every order is paid in the app; ADR-0023: the name Yummy Chops and the yummy247.com domain; ADR-0022: the brand's logo, icons and colours; ADR-0025: six services in the owner's order and names; ADR-0021: three services, Supplements & Skin Care and a minimal app home page (services superseded by 0025); ADR-0020: phone test apps find the test server by themselves; ADR-0018: Groceries, Pharmacy and Market Shopping (back as Shop & Groceries, Pharmacy and Buy Foodstuff); ADR-0019: receipts and the receipt printer; ADR-0012: one order pipeline for food, beauty and parcels; ADR-0013: gateway failover (its wallet and cash parts ended with ADR-0038); ADR-0014: Google Maps Platform behind the API; ADR-0015: interstate waybill; ADR-0016: Plus, rewards and group orders; ADR-0017: Yummy on WhatsApp), roadmap with the owner's product decisions |
| `services/api` | Catalog & search, deterministic pricing (fees, VAT, vouchers, ₦50 fee rounding), quotes, orders with a 17-state machine, Paystack/Flutterwave/sandbox payments, signed webhooks, refunds with finance approval, double-entry append-only ledger, settlements, rider payouts, dispatch scoring with offer timeouts and manual dispatch, OTP delivery & pickup codes, reviews, support tickets, onboarding approvals that set Firebase custom claims, admin analytics/forecast, audit log, outbox, Alembic migration; **multi-service**: merchant verticals (food, beauty) and cities (Lagos, Enugu), browse categories and promotions, Package Delivery (parcel quotes and orders, scheduled pickups released by a task, cancel-until-rider refunds, no-merchant settlement), customer order totals, Lagos/Enugu neighbourhood lookup, support contacts; **money (phase 2)**: gateway failover with a circuit breaker, automatic refund of duplicate payments, money guard on order status, migration 0002; **logistics (phase 3)**: interstate waybill (network of cities, hubs, carriers and lanes in configuration; deterministic line-haul pricing and expected dates; quotes and bookings; first- and last-mile rider jobs dispatched like packages; hub receive/depart/arrive/hand-over with compare-and-set milestones; public tracking numbers without personal data; carrier balances and payouts in the ledger; full refund until the package is with a rider or at a hub); **growth (phase 4)**: Yummy Chops Plus (member pricing in the engine, a daily job that reminds members before their time is over), Yummy points (earned on completion, reversed on refunds, redeemed for personal vouchers), referral codes with welcome and thank-you vouchers (monthly cap), group orders (shared cart, join codes, one order, split bill paid per member, the host can pay the rest, expiry refunds, refunds split between payers), migration 0003; **WhatsApp (phase 5)**: Meta webhook (verification challenge, `X-Hub-Signature-256` signatures), de-duplication by message id and one Cloud Task per message, linking a number by one-time code, customer-only channel tokens for Yummy, Yes/No approval buttons and payment links, shared locations used as the delivery address, `STOP` and disconnect in the app, masked numbers in audit, a sandbox sender and a WhatsApp simulator, an App Check exemption for Yummy Chops' agents service (which still cannot reach internal endpoints); 166 HTTP paths (with the 7 maps endpoints) |
| `services/agents` | **Yummy**: LangGraph graph (guard → router → specialist ⇄ tools), 8 agents, 50 typed tools (services, totals, navigation buttons, support contacts, parcel quote and booking, waybill routes and tracking, Plus, rewards and group orders added), replies in English, Pidgin, Igbo, Yoruba or Hausa, rule-based **offline mode** without a Gemini key, `interrupt()` approvals, Postgres/SQLite/memory checkpointers, thread ownership, tool audit, token/cost accounting, Gemini via env-pinned model; **WhatsApp (phase 5)**: accepts the API's channel tokens (customer role only), short plain replies on WhatsApp, a service credential on its API calls, orders and tickets tagged `whatsapp`, approvals that say where the order goes |
| Web | Customer site, **redesigned Glovo-style in the Yummy Chops logo's colours** (animated draggable service bubbles, /food, /beauty, /send, /discover with the **dish carousel** (most loved, new kitchens, top-rated kitchens; the app's plates; Order food opens the dish on the menu), /support, Profile-style account, mobile bottom bar, floating Yummy, **interstate waybill** booking with expected dates, a public `/track` page and a printable label, **Yummy Chops Plus**, **Rewards** (points, vouchers, invite friends) and **group orders** (Order with friends, join by code, split bill), **Connect WhatsApp** on the account page) plus SEO pages, JSON-LD, sitemap, checkout, payment callback, tracking, Yummy chat with approvals + voice; Partner dashboard (live board with alerts, menu editor, insights, settlements, hours), Command Centre (overview, order intervention, verification, refunds, payments, finance, **carrier payouts**, **hubs** (scan in, depart with a trip reference, arrive, hand over against the collection code), **growth** (Plus members and revenue, points, referrals, settings), support, AI monitoring, pricing config, flags, audit) |
| Mobile | `gud_meal_core` (Freezed models, Dio clients, auth port, theme from tokens), customer app **redesigned Glovo-style** (home with animated, finger-draggable bubbles drawn as original illustrations; Food and Beauty pages; Package Delivery; Discover with the **dish carousel**; Orders with spending; Support; Profile; **interstate waybill** booking, tracking history and collection code; **Yummy Chops Plus**, **Rewards** and **group orders** with split bill; **Order on WhatsApp** in Profile; draggable Yummy robot and chat), rider app (online/GPS, offers with countdown, pickup/transit/OTP delivery, package jobs with sender/recipient call buttons, waybill pickup and door-delivery jobs with a hub hand-over card, navigation, earnings, SOS, one ID card to get verified) |
| Maps | Google Places (New), Geocoding and Routes **only inside the API** (server key; keyless fallback to the neighbourhood table and labelled estimates): `/v1/places/*`, `/v1/delivery/estimates`; delivery fee, rider pay and ETA on the measured road distance (stored on the quote so the order prices the same); rider privacy (no pings while offline, ~1 km areas when idle, precise only on a delivery, cleared at the end); partner kitchen pins checked against the address and audited; operations live-rider map; cost controls (field masks, session tokens, caches, daily cap, traffic-aware switch, 3-minute live ETA refresh). Apps: address picker, nearby map, live delivery map (schematic without a key, Google tiles with restricted keys), rider turn-by-turn links; website checkout search and order map; partner Kitchen location; Command Centre Live riders; Yummy `find_nearby_restaurants` and `compare_delivery_times` |
| Firebase | Deny-by-default Firestore & Storage rules, composite indexes, quote TTL, emulator config, rules tests |
| Delivery | Dockerfiles, CI workflow, manual deploy workflow, Cloud Build config, GCP bootstrap & deploy scripts (service identities, channel-token and WhatsApp secrets, Firestore TTL for WhatsApp records). The three websites deploy as Cloud Run services too: one image per app (Next.js standalone output, non-root, smoke-tested in CI), browser settings from GitHub Environment variables, and Cloud Run's deterministic URLs, so CORS, the payment return page and the OIDC audience are right on the first deploy |

## What works (verified)

- Full order lifecycle through the HTTP API: quote → order → checkout → signed webhook → server verification →
  ledger → restaurant accept → dispatch → rider pickup → live tracking → OTP delivery → completion → settlement.
- The same lifecycle **in a browser** against the running stack (Firebase Auth emulator + API + Next.js):
  sign-in, menu customisation, voucher, server quote (₦13,499.38 with exact VAT), sandbox payment, callback
  verification, tracking with delivery code, completion, review; Command Centre showed matching GMV, a balanced
  trial balance and a generated settlement (₦9,775 net to the restaurant).
- The vision request (“₦10,000, best meal for two before 8pm, order it”) through the agents service against the
  real API: plans within budget, a draft order, an approval screen with the exact API total, then a payment link;
  declining never charges.
- **Yummy Chops Partner in a browser** (restaurant owner account, Auth emulator + API, sandbox-paid orders): live
  board with a “(n) New orders” title alert; reject with a reason → automatic full refund (₦18,031.88); accept with
  a custom prep time → start preparing → mark ready; pickup handover (a wrong code shows “Incorrect code”, the
  right code completes the order); sold-out toggle, item edit (₦1,650.50 + description) and a new item, all
  reflected in the public menu API; insights (gross ₦1,500, earnings ₦1,275 after ₦225 commission, 67%
  acceptance); payouts empty state; pause/resume reflected in the public listing; opening hours including
  past-midnight trading (Saturday 10:00–02:00). The ledger trial balance stayed equal (₦102,035.02 each side).
  Partner and Command Centre layouts checked at 375 px, 768 px and 1280 px: no horizontal page scroll.
- Flutter customer app (web build) rendering live restaurants and menus from the API.
- **Multi-service phase 1 in a browser** (phone-size viewport, Auth emulator + API + agents in offline mode):
  - *Mobile app (Flutter web build)*: home bubbles pop in, follow a drag and spring back, and a tap opens the
    service; Food and Beauty pages with categories, filters, popular brands and store cards; Discover; Support;
    Profile signed in and out. Yummy answered “What do you offer?” with service chips and a Pidgin question about
    spending in Pidgin. **Package Delivery booked end to end**: Lekki → Ikota, 8.4 km, small parcel quoted at
    ₦2,700 + ₦100 booking fee + ₦210 VAT = **₦3,010**, booked, paid in the sandbox, then shown as “Finding a rider”
    with the recipient code and a pickup → drop-off card.
  - *Website*: the same home bubbles and Yummy button, bottom tab bar, Food page, Support, and a parcel quote from
    the real API (Lekki → Yaba, 13.1 km: ₦3,650 + ₦100 + ₦281.25 VAT = ₦4,031.25).
  - Bugs found and fixed while testing: sign-in screen not closing after a successful sign-in, section titles
    squeezed by a spacer, Yummy greeting pushing its button off-screen, a bubble's rest position outside the
    physics bounds (never settled), validation messages hidden below the fold, food wording on parcel orders,
    filter pills wrapping, and the partner editor rejecting the new “product” item kind.
- **Phase 2 (money) on the running local stack** (Auth emulator + API + agents, demo accounts):
  - *Website*: a ₦10,000 wallet top-up started on the wallet page, approved on the sandbox checkout page and
    credited (statement shows “Wallet top-up”).
  - *API as the apps call it* (signed in with emulator tokens): payment options for a ₦6,655.63 order showed card ✓,
    wallet ✓ and pay on delivery ✗ “unlocks after your first order”; paying from the wallet sent the order to the
    restaurant and left ₦3,344.37; cancelling refunded ₦6,655.63 into the wallet at once; a package with ₦25,000
    cash on delivery priced at ₦1,900 + ₦100 + ₦380 collection fee + ₦178.50 VAT = ₦2,558.50; the Command Centre
    cash view showed ₦10,000 in customer wallets and refused the customer (403); Yummy read the wallet and its
    history and explained pay on delivery in Pidgin.
  - The visual pass of the new screens in the browser pane was limited because the pane was hidden during this
    session; the screens are covered by widget/component tests and the production builds.

- **Phase 3 (interstate waybill) on the running local stack.** The setup was the Auth emulator, the API and the
  agents with the demo accounts, signed in with emulator tokens as the apps are.
  - *Routes.* Lagos sends to Enugu (from ₦5,052.50, 1–2 days, door delivery). It also sends to Abuja and Port
    Harcourt (from ₦5,590, collection at a partner terminal).
  - *Door to door.* Lekki to Independence Layout (Enugu), 3.2 kg, with ₦25,000 cash on delivery:

    | Line haul | Pickup | Delivery | Booking | COD fee | VAT | Total |
    |---|---|---|---|---|---|---|
    | ₦5,100 | ₦1,300 | ₦1,100 | ₦200 | ₦380 | ₦606 | **₦8,686** |

    It was expected Tue 17 to Thu 19 Nov.
  - *Drop-off and collection.* Lagos (Lekki hub) to Abuja (Utako terminal), 1.5 kg of documents, **₦5,590**,
    booked and paid from the wallet.
    - The Lekki board listed the package, and the customer was refused access to the board (403).
    - A scan at the wrong hub was refused.
    - Receive, depart (trip LAG-ABJ-0907) and arrive followed.
    - A wrong collection code was refused; the right code completed and settled the order.
  - *Tracking and money.*
    - Public tracking showed six milestones and no names or phone numbers.
    - Yummy tracked the package by number.
    - Finance saw ₦3,000 owed to Sample Carrier North and recorded the payout. Paying more than was owed (422) and
      a hub agent recording a payout (403) were refused.
  - *Bugs found and fixed during this check:*
    - Pay on delivery was offered on door-to-door waybills.
    - An internal rider job could be sent to checkout.
    - Yummy's tracking reply kept the expected date after delivery and did not label the collection point.
  - *Not checked in a browser.* The browser pane was hidden, so the new screens were not checked visually: the
    website booking form, tracking page and label, the hub console, and the app screens. Component and widget
    tests and the production builds cover them.

- **Phase 4 (Plus, rewards, group orders) on the running local stack.** The setup was the Auth emulator, the
  API and the agents. Two demo customers took part: Ada and Bayo, the new `friend@yummychops.test`.
  - *Yummy Chops Plus.* ₦1,500 for 30 days (₦104.65 VAT included). Ada joined from her wallet. The same Jollof
    Junction order then cost less:

    | | Delivery | Service fee | Total |
    |---|---|---|---|
    | Before | ₦800 | ₦1,500 | ₦38,472.50 |
    | As a member | ₦0 | ₦750 | ₦36,806.25 |

    That is ₦1,666.25 saved, matching the quote's savings line. Paying again straight away was refused.
  - *Referrals.* Bayo applied Ada's code and got a ₦1,000 welcome voucher for orders from ₦3,000. Ada could not
    use her own code, and Bayo's personal voucher was "not recognised" in Ada's quote.
  - *Group order with split bill.*
    - Ada started a group at Jollof Junction, Bayo joined with the 6-character code, and each added items
      (₦33,000 and ₦3,000).
    - Ada locked the cart and placed one order for ₦36,806.25, with her Plus benefits applied to the group.
    - The shares came to ₦33,739.06 and ₦3,067.19 and add up exactly to the total.
    - Paying the whole order directly was refused (409).
    - Bayo paid by card in the sandbox and the order stayed `pending_payment`. Ada then paid from her wallet,
      and the order went to the restaurant with payment provider `group`.
  - *Yummy.* It confirmed Ada's membership date, gave her points and referral code, and listed Bayo's group order
    with "your share ₦3,067.19 (paid)".
  - *Staff view.* Finance saw 1 Plus member, ₦1,395.35 of Plus revenue (net of VAT), 1 referred customer and the
    voucher issued. The ledger trial balance was equal on both sides.
  - *Not checked in a browser.* The browser pane was hidden, so the new screens were not checked visually: Plus,
    Rewards, group orders and the Growth page. Component and widget tests and the production builds cover them.

- **Phase 5 (Yummy on WhatsApp) on the running local stack.** The setup was the Auth emulator, the API with the
  WhatsApp sandbox and the agents service in offline mode (no Gemini key). Messages went through the WhatsApp
  simulator, which signs them the way Meta does, so they took the real path: signature check, de-duplication,
  task, linking, Yummy, reply.
  - *Linking.* An unknown number got sign-up instructions only. Ada created a code in the app, sent
    `LINK 725514` and was connected. The app then showed her number masked (`+234 801 ••• 1111`).
  - *Ordering.*
    - "What do you offer?" listed the three services.
    - Ada shared a location (Lekki Phase 1) and asked "I have ₦10,000, find me food for 2 people". Yummy
      offered an Island Small Chops platter for ₦9,881.25.
    - "plan 1" brought Yes/No buttons under "Place order VQT3CV from Island Small Chops? Delivering to Lekki
      Phase 1, Lagos. You'll pay ₦9,881.25 securely on the payment page."
    - Typing "yes" returned a "Pay now" link to the payment page.
    - The order was saved with channel `whatsapp`.
  - *Paying and tracking.* After the sandbox payment, "where is my order?" answered "Sent to restaurant" with
    the expected time.
  - *Other.* A Pidgin question about the referral code got a Pidgin answer. `STOP` disconnected the number,
    and the audit log recorded the link and the unlink with masked numbers.
  - *Bugs found and fixed during this check:*
    - A WhatsApp customer had no way to give a delivery address, so shared locations are now used.
    - Food requests that followed a growth question stayed with the growth agent.
    - The approval did not say where the order would go.
    - WhatsApp orders could not be told apart from app chats with Yummy.
    - The deploy script did not pass the channel-token secret or the agents' service identity, so staging
      would not have started. Its `^@^` delimiter also split the service-account emails.
  - *Not checked.* Meta's real Cloud API was not called (there is no account yet). The browser pane was
    hidden, so the Connect WhatsApp screens on the website and in the app were not checked visually.
    Component and widget tests and the production builds cover them.

- **Google Maps integration on the running local stack** (no Google key: everything on labelled estimates;
  Auth emulator + API + customer web build + partner dashboard + Command Centre):
  - *Customer app*: nearby map for Lekki Phase 1 (10 restaurants, closest first, estimated times; the
    customer's pin drawn on top). Signed in by phone on the emulator, then Profile → Saved addresses → Find on
    map: "Lekki" found the neighbourhood, the pin preview said "Yummy Chops delivers here", and the address was
    saved with the street typed in.
  - *Partner dashboard*: Kitchen location card with zone and radius. A 13.1 km move was refused with "needs Yummy
    Chops to verify"; a nearby move saved with an edited street line.
  - *Command Centre*: Live riders with a Lagos/Enugu switch, 6 online riders shown as area-only.
  - Fixed while testing: the address list reopening after a pick, the street line being replaced by a
    neighbourhood name, the customer's pin hidden under a restaurant pin, the picker under the tab bar, and idle
    riders using the customer's marker.
  - Not checked in the browser: the website pages (an earlier dev server process still held port 3000; covered
    by component tests and type checks) and any real Google response (no key, no paid usage).

## What has been tested — results

| Suite | Result |
|---|---|
| **Reliable orders (2026-12-30)** | **5,778 automated tests pass**: server 2,251 (27 more need PostgreSQL or an emulator and run in CI), Yummy 762, customer website 805, shop dashboard 248, Command Centre 432, shared client 58, customer app 673, rider app 325, shared app code 207, release scripts 17; analyzers, type checks and the production builds of the three websites clean. All integration tests of the server also on a real PostgreSQL 16 server with real row locks (1,206), and with PostgreSQL 17 and Google's Firestore emulator together, with migration 0008 up, down and up again. Both Android apps build. **End to end against the running stack: 409 checks over 40 journeys, 0 failed**, with the money books balanced (new journeys: a shop that refuses, nobody answers, a rider who drops out, sold out after ordering, payments that go wrong, missing food, "I did not get it", the team steps in, choosing food, a login for somebody at a shop). 873 random orders and 23 money journeys went through trouble on purpose: the server stopped after every single step, the provider's news came late, twice or never; at the end the books and the refunds were right, and what was not is corrected or named in the report. What each of the 368 points came to: [UPGRADE_REPORT.md](UPGRADE_REPORT.md). Not tried yet: the new pages on a real phone, and everything that needs an account or a key | |
| **Platform audit (2026-12-25)** | **1,784 automated tests pass**: server 941 (3 more need PostgreSQL and run in CI), Yummy 166, customer website 230, shop dashboard 21, Command Centre 34, shared client 19, customer app 189, rider app 77, shared app code 90, release scripts 17; analyzers, type checks and the production builds of the three websites clean. **End to end against the running stack: 341 checks over 30 journeys, 0 failed**, with the money books balanced (`services/api/scripts/e2e_local.py`; new journeys: promo codes, switches that open and close a service, a rider's emergency). The main screens of the three websites and both apps were walked through in the browser, and both Android apps build (Android 16 target, 16 KB pages). Not tried yet: the new versions on a real phone | |
| **Where should we deliver? (2026-11-22, owner: "login using GPS/use my address/google map")** | Right after signing in, a customer with no saved address chooses how to set it: **Use my current location** (the phone's GPS, once), **Type my address** (search) or **Choose on the map** (drag the pin on Google Maps; shown when the build has a Maps key). It is saved as Home and its neighbourhood becomes the delivery area; "Not now" skips it. App: `features/location/delivery_location.dart`, the address picker opens on GPS or on the map. Website: `/where-to-deliver` after sign-in, and the map's home pin can be dragged when there is a browser key. Google sign-in switched on for the online test server (`yummy-chops-dev`) with the tester apps' SHA-1. Checked: customer app 76 tests (7 new, one a full sign-in), website 72 (4 new), analyzers and type checks clean, website production build. |
| **Six services (2026-11-21, [ADR-0025](adr/0025-six-services.md))**: the owner asked for Order Food, Pharmacy, Beauty & Skin Care, Shop & Groceries, Buy Foodstuff and Package Delivery, with everything that goes with them and nothing built twice | Pharmacy, groceries and market shopping came back from commit 1f45da5 (merged onto today's code, not rewritten) under the owner's names: 10 invented demo shops, products by the aisle, the over-the-counter rule, the partner product form, Yummy's words and the journeys. Food is shown as **Order Food**, Supplements & Skin Care as **Beauty & Skin Care** (beauty products again; supplements are in the pharmacies' Vitamins aisle). Home on the app and the website: six bubbles, two rows of three, in the owner's order; one shop of each new kind among the picks. The website's foodstuff page is /foodstuff. "Add your business" (website and app) asks the kind of business; a pharmacy must give its PCN premises licence; the Command Centre shows the kind on each application. Checked: API **686 passed**; agents 57; website **68** (16 files); shared client 11; Flutter shared code 52, customer app **69**, rider app 14; analyzers, lint and type checks clean (website, partner, Command Centre); the running stack passed **243 of 243** journey checks (pharmacy, supermarket and market-shopper orders included). New customer app build for phones (64-bit). Open: the owner's decisions in NEXT_STEPS.md (Plus basket, commission, pharmacy legal review). |
| **The brand (2026-11-18, [ADR-0022](adr/0022-brand.md)); renamed Yummy Chops (2026-11-19, [ADR-0023](adr/0023-yummy-chops.md))**: the owner's logo, its colours, the name | `scripts/make-brand-assets.py` makes every logo file from `assets/brand/yummychops-logo.webp`: the whole logo is both apps' icons (Android and iOS; the customer app's on white, the rider app's on a white disc on chocolate brown), the sign-in screens of the apps and the websites, and the Android launch screen; cut-outs of the emblem and the name make the website headers and favicons. The tokens, the header gradient, the assistant Yummy and every hard-coded colour use the logo's red, chocolate brown, orange-gold and leaf green; website headings use Nunito. The platform was first called Gud Meal, then Yummy Chops (2026-11-18); on 2026-11-19 the owner renamed it Yummy Chops: the logo's lettering, every name people read, Yummy points, YC- receipt and voucher numbers, the yummy247.com addresses and the demo accounts (@yummychops.test); the same day the assistant Gudy was renamed Yummy and the GitHub repository became `yummy_chops`. |
| **Three services and a minimal home (2026-11-18, [ADR-0021](adr/0021-supplements-and-skin-care-minimal-home.md))**: the owner removed Groceries, Pharmacy and Market Shopping, renamed Beauty & Skin care, and asked for a Glovo-like minimal home | Removed from the app, website, partner dashboard, Yummy, API and demo data (the API now refuses those services). The service id stays `beauty`; every name a person reads says Supplements & Skin Care, and the demo shops now sell vitamins and supplements instead of make-up, fragrance and hair care. Yummy's supplements rule: no diagnosis, doses or health claims. The home page, in the app and on the website, shows only the address, three big bubbles and the picks. Tests: API 659, agents 57, website 55, shared app code 52, customer app 61, rider app 14. |
| **Test apps find the test server by themselves (2026-11-17, [ADR-0020](adr/0020-test-apps-find-the-test-server.md))**: the computer's Wi-Fi address changed three times in one day, and each change needed both apps rebuilt and installed again | A phone test build now looks for the computer when it starts: the address that worked last time, the address it was built for, the addresses of earlier builds, then every address on the phone's own Wi-Fi. It says so when it cannot find the computer and takes a typed address; when the app comes back to the front and the server no longer answers, it offers to look again. The payment sandbox page follows the computer's current address, so the stack needs no restart. Store builds never search. Tests: `mobile/core/test/test_server_test.dart`, `test_server_connection_test.dart`, `services/api/tests/unit/test_phone_test_address.py`. **Not run on a phone yet.** |
| **The app has everything the website has (2026-11-17, owner: the app is the priority)** | Compared screen by screen and added to the customer app: the home page's closing sections (three "why Yummy Chops" cards, the "Sell on Yummy Chops. Ride with Yummy Chops." banner, See all); "Continue with Google" on the sign-in screen; "Use my current location" in the delivery-area picker and as one tap at checkout; in the profile: food preferences, download my data, track a package, add your business, ride with Yummy Chops, FAQ with privacy and terms; new screens `/help`, `/track`, `/partner-with-us`, `/ride` (`mobile/customer/lib/features/info/info_screens.dart`); Discover's in-demand list now covers every kind of shop. Tests: `mobile/customer/test/parity_test.dart` (12). Found on the way: profile rows could run off the screen with large text and showed no tap ripple; the Support answer about payment still said the wallet was coming soon (app and website). Google sign-in on a phone was checked only against the sign-in emulator (it accepts the stand-in credential the test build sends); the real Google account chooser needs the Firebase project |
| **Audit of the order flow (2026-11-17)**: customer chooses items, address and payment → shop receives, accepts, prepares → rider accepts, collects, delivers → order completed and rider earnings recorded | Every delivery in `services/api/scripts/e2e_local.py` now asserts all four steps, including that the order reaches `completed` and that the rider's ledger balance rises by exactly the offered pay. Full run against the live local stack: **243 passed, 0 failed** over 22 journeys (browsing, account, food by card, food in one payment, pickup, wallet, pay on delivery, beauty, groceries, pharmacy, market, package, interstate waybill, group order, Plus and rewards, support, partner tools, sign-ups, payouts, Command Centre, access control, Yummy). The owner's own situation was replayed too (one customer, only `rider@` online, nobody at the shop): food, beauty, package, groceries, pharmacy and market all paid, were accepted by the demo shop autopilot, reached that rider, were delivered and completed, with earnings and receipt recorded. Bug found and fixed on the way: signing in from the Orders tab of the customer app left the Sign in screen open instead of returning to Orders (`sign_in_screen.dart`, test `sign_in_return_test.dart`) |
| **Receipt printer (2026-11-17, [ADR-0019](adr/0019-receipt-printer.md))** | After a card or wallet payment the customer sees a thermal printer marked "Yummy Chops"; the red PRINT button prints the receipt of that order (items, fees, VAT, total, how it was paid) and keeps it under "My receipts". API: `GET`/`POST /v1/orders/{id}/receipt`, `GET /v1/receipts` (5 tests). Website: `components/ui/receipt-printer.tsx` (needs the `motion` package), `/orders/{id}/receipt`, `/receipts` (9 tests). App: `features/receipts` (6 tests; the phone vibrates instead of playing the printer sound). Checked in a browser on the website: payment return page → printer → PRINT → receipt printed, saved, listed, torn off |
| **Groceries, Pharmacy and Market Shopping (2026-11-17, [ADR-0018](adr/0018-groceries-pharmacy-market.md); removed 2026-11-18)** | Three more services through the same order pipeline: 10 invented demo shops (supermarkets, pharmacies, market shoppers) in Lagos and Enugu, products by the aisle with brand, size or market measure, stock, choices and "From" prices; pharmacies are over-the-counter only (prescription-only products are hidden and refused). Customer app and website: six home services, a page per service, aisle-style shop pages. Partner dashboard: product form. Yummy: finds products and opens the new services. API tests `test_retail_services.py` (13), live journeys `grocery_order`, `pharmacy_order`, `market_order` |
| **App icon (2026-11-17)** | Superseded on 2026-11-18 by the owner's logo ([ADR-0022](adr/0022-brand.md)), lettered Yummy Chops since 2026-11-19 ([ADR-0023](adr/0023-yummy-chops.md)). |
| **Second phone test by the owner (2026-11-17)**: a paid package (Ajah to VGC, cash on delivery) still never reached the rider app; all food shops were closed at night | Causes: dispatch only ever looked 6 km around the pickup and the only rider was 11.5 km away; shops keep Lagos opening hours. Fixed: the search widens by 3 km each round with nobody to ask (up to 30 km; first radius `DISPATCH_PICKUP_RADIUS_KM`); a missed offer comes back as soon as the rider may be asked again (`DISPATCH_REOFFER_SECONDS`, 5 minutes by default); extra looks triggered by riders coming online no longer pile up retries. Local testing mode (`scripts/dev.mjs`, see LOCAL_DEVELOPMENT.md section 6): demo shops open around the clock, a 40 km radius, re-offers after 20 seconds, a N1,000,000 rider cash limit, and with `--lan` a **demo shop autopilot** that accepts and packs food and beauty orders because nobody is at the shop's dashboard during a phone test (the two `DEMO_` switches are refused in staging and production). Replayed live with only `rider@yummychops.test` online and nobody playing the shop: the owner's exact package (N2,418.75, offered at 11.54 km, N2,500 cash collected and handed in), a food order and a beauty order (shop accepted by itself, offer after 16 s), and a missed offer (back 20 s after it ran out). Also found: the rider app counted an offer down with the phone's clock against the server's deadline, and this PC's clock was 16 s slow, so a 45 s offer showed 28 s on the phone (a phone whose clock runs a minute fast would show every offer as expired). `GET /v1/rider/offers` now sends `expires_in_seconds` and the app counts down from it. End-to-end check **157 / 157** with the autopilot on. Tests: API **645** (8 new: widening search, re-offer timing, no piled-up retries, seconds left on offers, always-open shops, autopilot, switches refused outside local), Flutter core **20** |
| **Phone test by the owner (2026-11-17)**: customer side worked; the rider app never received a job | Causes: the rider app only sent its position after moving 25 m, so a rider waiting in one place looked silent after 3 minutes and was never offered anything; a rider whose offer ran out was excluded from that job for good, and dispatch stopped after 8 rounds; locally, 5 demo riders nobody holds took the offers first. Fixed: the app sends its position on going online and every minute; dispatch asks a rider again 5 minutes after a missed offer (never one who declined), keeps trying every 2 minutes after alerting ops, and offers waiting jobs as soon as a rider comes online, shows up again or finishes a delivery; local mode keeps only `rider@yummychops.test` online. Also fixed: rider earnings never loaded (`earned_last_7_days_kobo`), the rider's item list was empty (the API sends `items`), the delivery screen did not refresh while waiting at the shop, and an unpaid order had no way to pay again (new **Finish paying** card). The rider home screen is now a dashboard (online status, location shared, earnings, deliveries, rating, offers with a buzz). Checked by driving the rider app (browser build) through a food, a beauty and a package delivery, and the customer app's order and Finish paying screens. New end-to-end journey (owner's request): food paid in **one checkout** covering food, delivery fee, service fee and VAT (₦16,000 + ₦800 + ₦800 + ₦120 = ₦17,720, exactly one payment), then a rider is found and delivers; the payment splits into kitchen ₦13,600 (food minus 15% commission), rider ₦609.90 and Yummy Chops ₦3,510.10, and the ledger balances. End-to-end check **157 / 157**. Tests: API **637** (5 new dispatch tests), Flutter core **19** / customer **42** / rider **14** |
| **End-to-end audit of the running stack (2026-11-17)**: `services/api/scripts/e2e_local.py`, every journey over HTTP with Auth-emulator accounts (browsing, account, food by card with kitchen, rider and delivery code, pickup with handover code, wallet top-up/pay/cancel-refund, pay on delivery with rider cash remittance, beauty, bike package, Lagos→Enugu waybill through both hubs, group order with split bill, Plus, rewards, support and disputes, partner tools, rider and shop sign-up approvals, payouts and settlements, 23 Command Centre views, access control, Yummy), then the same through the Wi-Fi address; plus a browser walk-through (website order → kitchen dashboard → rider → "Completed" live on the website, Command Centre, customer app) | **137 / 137 steps passed** (44 / 44 over Wi-Fi). Fixed on the way: newly approved shops were listed to customers with an empty menu (now *pending* until they open with at least one item); partner dashboard and Command Centre had no sign-out under 1024 px; the website payment return page forced a sign-in for app payments; the login page's `next` allowed `//other-site` redirects; `npm test` failed for the two dashboards without tests; Android test builds could not reach a laptop (sign-in host fixed at 10.0.2.2, cleartext blocked) and showed `gud_meal_customer` as the app name. Suites after the fixes: API **632 passed**, agents **56**, web **47**, api-client **11**, Flutter **17 / 41 / 10**, lint, analyzers and type checks clean. Android test APKs built locally with `scripts/build-test-apk.mjs` (customer 59 MB for all phones, rider 19 MB for 64-bit phones) and served on the Wi-Fi; not yet installed on a phone |
| API unit + HTTP integration (SQLite) | **610 passed**, 3 skipped (PostgreSQL-only); 21 new for phase 5: webhook signatures and parsing, masked numbers, shared locations, approval buttons and payment links, channel tokens (expiry, tampering, customer role only), linking by code (single use, expiry, rate limit, one number per account), unknown numbers, Yummy conversations with approvals, rate limits, `STOP`, the simulator, and the agents service skipping App Check without opening internal endpoints; 53 for phase 4: Plus pricing (free delivery threshold, service fee discount, savings equal the price difference, vouchers, totals always add up), VAT-inclusive split, fair allocation and bill shares (20 random cases), points and codes, Plus postings; joining by wallet and card, member prices, early renewal, wallet auto-renewal with one reminder, cancelling, lapses; points on completion, double for Plus, redeeming, refunds taking points back, referrals and the monthly cap; group orders end to end, expiry refunds, the host paying the rest and late payments refunded, refunds split between payers, host-pays mode and the rules; 31 for phase 3: line-haul pricing and weight limits, departures around the cut-off and Sundays, expected dates, stage labels, waybill postings always balance (15 random cases), state rules and flow guard, catalogue, quote validation, door to door with two rider jobs, hubs, COD and ledger, drop-off and hub collection paid from the wallet, cancellations, hub permissions and network configuration, no pay on delivery or rider-job checkout; 47 for phase 2: postings always balance, COD fee, state rules and money guard, wallet top-up/pay/instant refund, card refunds to the wallet, duplicate payment refund, pay on delivery end to end with rider cash and hand-ins (bank and earnings offset), cancellations without refunds, eligibility rules, dispatch cash limit, vendor COD with payouts and move to wallet, gateway failover and circuit breaker |
| API integration on PostgreSQL 16 incl. append-only and unbalanced-transaction triggers, and a race test proving two simultaneous wallet payments cannot overspend (it fails when the account lock is removed) | **116 passed** in CI with the WhatsApp tests (108 on embedded PostgreSQL locally at phase 4) |
| Alembic upgrade / `alembic check` / downgrade / upgrade (with migrations 0002 and 0003) on PostgreSQL 16 | passed |
| Agents (routing, permissions, approvals, isolation, injection, redaction, failure recovery, cost, Gemini schema, Yummy offline mode in 5 languages, parcel booking via tools, wallet and cash questions, waybill routes and tracking, Plus, points and group orders, WhatsApp channel tokens and service credentials, WhatsApp orders tagged and approvals that name the address, food requests routed back to the customer agent) | **49 passed**, 1 skipped (live Gemini needs a key) |
| TypeScript (api-client 7, web 23) + 3 Next.js production builds with type-check | **30 passed**, builds OK |
| Flutter core / customer / rider | **12 / 35 / 8 passed** (Connect WhatsApp, Plus join, rewards and redeeming, group bill and paying a share, starting a group, bubble drag-and-spring-back, Food page, Yummy button, Orders spending, parcel form, cash on delivery for packages, payment choice, wallet, Discover, interstate waybill booking, rider package job, rider cash confirmation, rider hub hand-over), analyzer clean |
| Google Maps ([ADR-0014](adr/0014-google-maps-platform.md)), on the code merged with phases 3–5 | API **631 passed**, 3 skipped (21 maps: request shapes, keyless fallback, caching, daily cap, measured pricing, outage fallback, rider privacy, live ETA throttle, kitchen pins, live map); agents **56 passed** (7 location); Flutter core / customer / rider **17 / 41 / 10** (5 / 6 / 2 maps); web **27** and api-client **10** (4 + 3 maps); ruff, analyzers and all type checks clean; Next.js production builds of the three sites passed locally before phase 5 was merged |
| Discover dish carousel on the website (the app's carousel and plates, ported to the web) | web **45 passed** (18 new: title split, timeline and band, plates for every dish family, arrows, pager, keys and swipes, auto-play pausing on hover, the pause button and reduced motion, switching lists, the feed's retry, Order food opening the dish on the menu); api-client **11 passed**; type check clean; Next.js production build of the website passed; checked in the browser at phone and desktop sizes, light and dark |
| Firestore & Storage rules tests (Firebase emulators) | **passed in CI** ([run](https://github.com/Hubert24hrs/yummy_chops/actions/runs/43931811599)); they run on a computer with Java 21, too |
| Firestore DocumentStore contract tests against the emulator | **8 passed in CI** (memory + Firestore backends) |
| Docker images build + API container smoke test | **passed in CI**; not runnable locally without Docker |
| Full CI (6 jobs) on GitHub Actions | **all green** on the phase 5 push ([run](https://github.com/Hubert24hrs/yummy_chops/actions/runs/43931811599)) |

## What has been deployed

- **The three websites on Vercel** (free Hobby plan), built from GitHub `main`: https://yummy247.com (www redirects to
  it), https://partner.yummy247.com and https://admin.yummy247.com. They work with the online test server.
- **The online test server** in the Google Cloud project `yummy-chops-dev` ([DEPLOYMENT.md](DEPLOYMENT.md) section 8):
  the API and Yummy on Cloud Run, Cloud SQL, Firestore, real Firebase sign-in, Paystack test mode, Gemini on Vertex AI,
  Google Maps. Invented shops run by a job every minute. Tester apps: https://yummy-chops-dev.web.app.
- **The domain** `yummy247.com` (Namecheap) and **email** `customercare@yummy247.com` (Zoho Mail, Forever Free).

## What has not been deployed

- A production project: it does not exist yet (paid; the owner approves the cost first).
- The apps in Google Play and the App Store ([PLAY_STORE.md](PLAY_STORE.md)).
- Yummy on WhatsApp (built, switched off: it needs a Meta business account).

## Payment integration status

Paystack works in test mode on the online test server: checkouts, payment checks and signed webhooks. Still to see: a
webhook confirming a payment made on that server. Flutterwave is built as the backup and tested without a real account.
There is no wallet and no cash ([ADR-0038](adr/0038-everything-paid-in-the-app.md)): refunds go back the way the customer
paid, by the rules in [ADR-0041](adr/0041-refund-rules-and-daily-check.md). Withdrawals of riders, payments to shops and to carriers
are recorded by finance by hand.

## Security status

Implemented: token verification, roles, data isolation, deny-by-default rules, webhook signatures, idempotency,
append-only ledger and audit log, rate limits, AI guardrails, App Check tokens from the websites once a site key is set.
Outstanding: App Check in the phone apps tried with Google Play (needed before production), an outside security test,
distributed rate limiting, data protection documents.

## Outstanding issues

1. **App Check has not been tried in the phone apps**: the production API refuses apps that do not prove they are genuine. The
   bundles for Google Play send the proof (Play Integrity); it can only be tried once the apps are in Play's internal testing.
2. **Notifications on phones** are online ([ADR-0037](adr/0037-phone-notices.md)) but not yet confirmed on a real
   phone's screen: the tests cover both sides and Google accepts the messages; sound, a closed app and phones that save
   battery hard can only be tried on phones.
3. The apps were tried on the owner's phone (the tester apps), not yet on several phones, cheap and old ones included.
4. Shops without photos show drawings. Order tracking asks the server every few seconds.
5. Rate limiting is per Cloud Run instance; refunds via Flutterwave need the transaction id.
6. Yummy on WhatsApp is **switched off**. Voice notes and photos are not supported there. Order news by WhatsApp also needs a
   message template approved by Meta.
7. No phone or WhatsApp number for customer care yet: shown as "coming soon" until `SUPPORT_PHONE` and
   `SUPPORT_WHATSAPP` are set. The email address is set up; its first test message is still to be sent.
8. A refund by card or bank transfer takes the bank up to 10 working days. Some bank transfers can only be paid back once the
   customer has given an account for it on the page of the order.
9. The nightly comparison reads Paystack's lists. Days with payments through Flutterwave are marked "not compared": how to read
   its lists is not known here, and the fees it takes are not on our books.
10. A stopped order or waybill is not set going again; a new one is made. Meal subscriptions are not built: reliable orders first.
11. The interstate waybill runs on a sample network and shows "coming soon" on any real server until real hubs and
    carriers are entered ([ADR-0015](adr/0015-interstate-waybill.md)). Its exceptions (failed deliveries, unclaimed or
    damaged packages, returns) are handled by people, and hub agents can scan at any hub.
12. Plus is renewed by hand after a reminder. Plus fees count as income when paid. Points are reported, not booked.
13. A refund of a split bill appears as one request per payer; finance should decide them together.
14. Delivery areas, hubs and carriers are set by script or in settings, not on a page of their own; closing a rider's or a
    shop's account is done by hand. The first administrator still comes from a script.
15. This machine has no Docker and no Android emulator: images are built in CI, and the apps are checked by tests, in
    the browser and on the owner's phone.

## Required user actions

The list in the right order is in [PLAY_STORE.md](PLAY_STORE.md) (business, software, Google Play) and
[NEXT_STEPS.md](NEXT_STEPS.md). The facts only the owner knows (company, policies, prices, licences, shops, riders, team)
are collected in a private sheet, never in this public repository.

## Estimated monthly infrastructure cost

About **$430–820/month for production** at launch scale (300 orders/day, 2,000 AI turns/day), $65–130 staging,
$0–80 dev, including the three websites — excluding payment fees and SMS. Details and assumptions: [COST_ESTIMATE.md](COST_ESTIMATE.md).

## Recommended next steps

1. The reliable-orders upgrade online on the test server, and notifications tried on the owner's phone there.
2. The owner's facts: company, policy rules, prices, licences; Paystack activation.
3. A production project with an empty database, backups and alerts, then the first real shops and riders.
4. Google Play internal testing, a round on several phones, then the review ([PLAY_STORE.md](PLAY_STORE.md)).
5. An evaluation set for Yummy in all five languages (Pidgin, Igbo, Yoruba and Hausa reviewed by native speakers).
6. A small pilot in one area, a load test, then more areas.
