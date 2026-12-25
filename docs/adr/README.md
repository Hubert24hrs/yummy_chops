# Architecture Decision Records

| # | Decision | Status |
|---|---|---|
| [0001](0001-monorepo-separate-deployables.md) | Monorepo with separately deployable apps | Accepted |
| [0002](0002-firestore-plus-postgres.md) | Firestore for real-time data, PostgreSQL for money | Accepted |
| [0003](0003-langgraph-separate-service.md) | LangGraph as an independent Cloud Run service | Accepted |
| [0004](0004-order-state-machine-in-backend.md) | Order state machine only in the API | Accepted |
| [0005](0005-integer-kobo-and-server-quotes.md) | Integer kobo and server-stored quotes | Accepted |
| [0006](0006-payment-provider-adapter.md) | Payment provider adapter; platform collects then settles | Accepted |
| [0007](0007-append-only-double-entry-ledger.md) | Append-only double-entry ledger | Accepted |
| [0008](0008-agent-tool-registry.md) | Typed, permissioned agent tool registry with approval | Accepted |
| [0009](0009-repository-ports-and-adapters.md) | Repository ports with Firestore and in-memory adapters | Accepted |
| [0010](0010-events-outbox-pubsub-tasks.md) | Transactional outbox → Pub/Sub; Cloud Tasks for timers | Accepted |
| [0011](0011-gemini-model-configuration.md) | Gemini model chosen by environment, pinned in production | Accepted |
| [0012](0012-multi-service-platform.md) | One order pipeline for Food, Beauty & Skin care and Package Delivery | Accepted |
| [0013](0013-wallet-and-cash.md) | Yummy Chops wallet, pay on delivery, vendor cash-on-delivery, gateway failover | Replaced by 0038 (the failover stays) |
| [0014](0014-google-maps-platform.md) | Google Maps Platform behind the API: places, routes, private live tracking | Accepted (key and billing approval pending) |
| [0015](0015-interstate-waybill.md) | Interstate waybill: hubs, rider legs, partner line haul, public tracking | Accepted (sample network) |
| [0016](0016-plus-rewards-group-orders.md) | Yummy Chops Plus, Yummy points and referrals, group orders with split bill | Accepted (defaults to confirm) |
| [0017](0017-assistant-on-whatsapp.md) | Yummy on WhatsApp: number linking, customer-only channel tokens, signed webhooks | Accepted (Meta account pending) |
| [0018](0018-groceries-pharmacy-market.md) | Groceries, Pharmacy and Market Shopping: three more shop services, products by the aisle, over-the-counter only | Accepted again 2026-11-21 under new names (see 0025) |
| [0019](0019-receipt-printer.md) | Receipts: the receipt printer after payment, receipts kept under the customer's profile | Accepted |
| [0020](0020-test-apps-find-the-test-server.md) | Phone test apps find the test server on the Wi-Fi by themselves; the payment sandbox page follows the computer's address | Accepted (not yet run on a phone) |
| [0021](0021-supplements-and-skin-care-minimal-home.md) | Three services: Food, Supplements & Skin Care (was Beauty & Skin care), Package Delivery; a minimal home page in the app and on the website | Accepted; services superseded by 0025 |
| [0022](0022-brand.md) | The brand: logo, icons and colours from the owner's logo (named GudMeals at first) | Accepted; name superseded by 0023 |
| [0023](0023-yummy-chops.md) | The name Yummy Chops (logo lettering, every name people read, YC numbers, Yummy points), the assistant renamed Yummy (was Gudy), and the yummy247.com domain | Accepted |
| [0024](0024-public-test-link.md) | A temporary public test link (ngrok, a gateway that lets only the tester in) so someone elsewhere can try the app | Accepted |
| [0025](0025-six-services.md) | Six services in the owner's order: Order Food, Pharmacy, Beauty & Skin Care, Shop & Groceries, Buy Foodstuff, Package Delivery; every kind of shop can sign up | Accepted (owner decisions open) |
| [0026](0026-online-test-server.md) | An online test server anyone with the tester app can use: Cloud Run, real sign-in (email and Google), Paystack test mode, the demo shops | Accepted (waiting for Google to allow billing) |
| [0027](0027-rider-kyc.md) | Rider sign-up and KYC (documents, NIN, two guarantors, a selfie) checked by hand by the team, with a Verified badge | Accepted; the documents replaced by 0039 |
| [0028](0028-business-branches-and-split-payments.md) | Businesses with a unique ID (YCB-…), branches that sell one menu (customers order from the nearest), and card payments split by Paystack so the business's share goes straight to its bank account | Accepted (subaccounts wait for Paystack activation) |
| [0029](0029-new-logo-and-app-icon.md) | The owner's new logo (the chef under her arch, Yummy247) and app icon (a white chef's hat with a green "yc" on red; the rider app's on chocolate brown) across the apps and websites | Accepted |
| [0030](0030-mixed-cart-one-payment.md) | One cart for items from every shop and service, one order per shop (each with its own delivery fee and rider), all paid with one payment (`POST /v1/checkouts`); items removable in the cart; "Phone number" label | Accepted |
| [0031](0031-rider-trips.md) | A mixed cart is one rider trip: one offer for every shop, stops in the quickest order then the customer (`GET /v1/rider/trip`, Google Maps link), each shop's phone, one delivery code | Accepted |
| [0032](0032-guest-mode-and-profile-sign-in.md) | Customer app: a quiet guest account instead of sign-in walls; Profile saves the account with Google (Apple when set up), Home address by GPS, unlock with fingerprint | Accepted |
| [0033](0033-phone-test-fixes-city-wide-delivery.md) | Phone-test fixes: shops deliver city-wide, nearest goods first, phone number required for delivery, payment checked while the page is open, Orders refresh, native Google sign-in on phones | Accepted |
| [0034](0034-menu-photos-and-spreadsheet-import.md) | The shop's own photo on every item; menus brought in from a spreadsheet | Accepted |
| [0035](0035-account-deletion-and-privacy-policy.md) | Account deletion (`DELETE /v1/me`: refused while an order is unfinished or the account works on the platform; personal data erased, orders and ledger kept without contact details, the sign-in account deleted last), chats with Yummy deleted, public `/delete-account` and `/privacy` pages | Accepted |
| [0036](0036-switches-and-audit-rules.md) | Switches that work (pharmacies wait on a real server for a licence; the wallet's switches ended with 0038) and the rules settled by the platform audit | Accepted |
| [0037](0037-phone-notices.md) | Notifications on phones: a kind for every message, one record per signed-in phone, a ring of its own for new jobs, jobs for riders whose app went quiet | Accepted (online; not yet confirmed on a phone's screen) |
| [0038](0038-everything-paid-in-the-app.md) | Everything is paid on the payment page (card, bank transfer or USSD): no wallet, no pay on delivery, riders carry no money | Accepted |
| [0039](0039-riders-one-id-card.md) | A rider is verified with one photo of one valid ID card, still checked by hand by the team | Accepted |
| [0040](0040-reliable-orders.md) | Reliable orders: an arrival time that is kept up to date, riders called in time, one rider per job, the order watch with alerts for the team, limits as settings | Accepted |
| [0041](0041-refund-rules-and-daily-check.md) | Refunds by rule (which part, who bears it, who agrees), told step by step and done only when the provider says so; bank details only when needed; the books checked against the provider every night; a money report | Accepted |
| [0042](0042-support-requests.md) | Support requests as conversations with a reference, photos and targets for answering; shops and riders ask too; finding and blocking a customer; the team's own page | Accepted |
| [0043](0043-shop-and-rider-records.md) | How shops and riders are doing: figures from what was theirs only, one score for shops that our team sees, pauses that end by themselves, counting what is left, notices in shops' browsers, an optional photo at the door | Accepted |
| [0044](0044-reaching-people.md) | Reaching people: a list of notices with a dot, few choices, text messages, e-mail and WhatsApp next to the app, one number between customer and rider | Accepted (no provider account yet: the other ways are off) |
| [0045](0045-choosing-food.md) | Choosing food: the name finds the dish, only what can be delivered there, filters, dishes for each customer, ordering again, addresses with estate, building and gate | Accepted |
| [0046](0046-sold-out-after-the-order.md) | Something is sold out after the order: the shop says so and may offer something else, the customer decides, nothing gets dearer, and what they don't get is refunded at once | Accepted |
