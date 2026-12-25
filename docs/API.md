# API reference

- Interactive docs (local): http://localhost:8000/docs (FastAPI / OpenAPI 3.1). Disabled in production.
- Machine-readable spec: [`packages/api-client/openapi.json`](../packages/api-client/openapi.json)
  (regenerate with `.venv/Scripts/python scripts/export_openapi.py ../../packages/api-client/openapi.json` in
  `services/api`, whenever a route or a field changes).
- Agents service: http://localhost:8100/docs — `POST /v1/chat`, `POST /v1/chat/{thread_id}/approval`,
  `GET /v1/threads`, `GET /v1/threads/{id}/messages`, `DELETE /v1/threads/{id}`, `GET /v1/admin/metrics`.
  `POST /v1/chat` takes `channel` (`app`, `web`, `partner`, `admin` or `whatsapp`) and, from the
  WhatsApp channel, an optional `delivery_address` (a location the customer shared).

## Conventions

| Topic | Rule |
|---|---|
| Auth | `Authorization: Bearer <Firebase ID token>`; optional `X-Firebase-AppCheck` (required when enforced). Yummy's WhatsApp chats use a channel token (`gmc1.…`, customer role only, 10 minutes) that the API issues itself |
| Service calls | Yummy Chops' agents service sends `X-Service-Authorization: Bearer <Google OIDC token>` (shared `X-Internal-Token` locally) and is then exempt from App Check; the user's own token is still required |
| Money | integer kobo, fields end in `_kobo` |
| Idempotency | `Idempotency-Key` header (8–200 chars) required on `POST /v1/orders`, `POST /v1/orders/{id}/checkout`, `POST /v1/rider/payouts`; replays return the stored response with `Idempotent-Replayed: true` |
| Errors | `{"error": {"code", "message", "details", "request_id"}}` with stable codes (`price_changed`, `quote_expired`, `invalid_transition`, `voucher_invalid`, `out_of_delivery_area`, `rate_limited`, …) |
| Webhooks | `POST /v1/webhooks/paystack` (`x-paystack-signature`), `POST /v1/webhooks/flutterwave` (`verif-hash`), `POST /v1/webhooks/whatsapp` (`X-Hub-Signature-256`) |
| Internal | `/internal/*` accepts only Google OIDC tokens from allowed service accounts (shared secret locally) |

## Route groups

`/v1` public catalog · `/v1/me`, `/v1/quotes`, `/v1/orders`, `/v1/payments`, `/v1/meal-plans`, `/v1/support`,
`/v1/applications` (customers) · `/v1/partner/restaurants/{id}/…` (restaurant roles) · `/v1/rider/…` (riders) ·
`/v1/admin/…` (staff permissions) · `/internal/tasks|events|jobs` (Cloud Tasks, Pub/Sub, Scheduler).

## Multi-service endpoints (2026-11-15)

| Method & path | Who | Purpose |
|---|---|---|
| `GET /v1/services?city=` | public | Order Food, Pharmacy, Beauty & Skin Care, Shop & Groceries, Buy Foodstuff, Package Delivery (ids `food`, `pharmacy`, `beauty`, `grocery`, `market`, `parcel`, in that order): availability, partner counts, coming-soon options |
| `GET /v1/services/{food\|pharmacy\|beauty\|grocery\|market}/categories?city=` | public | Browse categories with merchant counts (Promotions, Local food, Drinks, Pain & fever, Skincare…) |
| `GET /v1/restaurants?vertical=food\|pharmacy\|beauty\|grocery\|market\|all&city=&category=&pickup=` | public | Merchants for a service; cards carry `vertical`, `city`, `promotions` and, for market shoppers, `badge: "Shopper"` |
| `GET /v1/search?q=&vertical=&city=` | public | Dishes/products and stores; each hit carries its `vertical` |
| `GET /v1/cities` · `GET /v1/places/areas?city=` · `GET /v1/places/resolve?q=` | public | Launch cities and neighbourhood centres for addresses without a map pin |
| `POST /v1/parcels/quotes` · `GET /v1/parcels/quotes/{id}` | customer | Price a package delivery (same city, size, contents, optional `scheduled_for`) |
| `POST /v1/parcels` (Idempotency-Key) | customer | Create the parcel order from a quote; pay with `POST /v1/orders/{id}/checkout` |
| `GET /v1/me/order-summary` | customer | Paid orders, total spent (net of refunds), per service, this month, favourite store |

The six services and their names are in [ADR-0025](adr/0025-six-services.md). Shops that sell by the aisle
([ADR-0018](adr/0018-groceries-pharmacy-market.md)):

- A pharmacy, supermarket (Shop & Groceries) or market shopper (Buy Foodstuff) is a merchant with `vertical`
  `pharmacy`, `grocery` or `market`. `GET /v1/restaurants/{id}` returns its aisles as `sections`.
- Products carry `unit_label` (size or market measure), `brand`, `emoji` and `is_available` (stock).
- Pharmacies are over-the-counter only. A product with `requires_prescription` is never returned to customers,
  and a quote that names it gets `409 item_unavailable` with `details.reason = "prescription_required"`.
- Partner item endpoints accept `unit_label`, `brand`, `emoji` and `requires_prescription`.
- `POST /v1/applications/restaurant` takes the kind of business in `vertical` (default `food`); a pharmacy must
  send `pcn_licence_number` (its PCN premises licence) or gets 422.

## Receipts ([ADR-0019](adr/0019-receipt-printer.md))

| Method & path | Who | Purpose |
|---|---|---|
| `GET /v1/orders/{id}/receipt` | the order's customer | The receipt of a paid order: seller, lines, charges, total, how it was paid. `saved` is false until it is printed. `409 order_not_paid` before payment |
| `POST /v1/orders/{id}/receipt` | the order's customer | PRINT was pressed: keeps the receipt under "My receipts" and counts the copy (`print_count`) |
| `GET /v1/receipts?limit=` | customer | The receipts the customer has printed, newest first |

## Wallet, pay on delivery and cash on delivery (phase 2)

| Method & path | Who | Purpose |
|---|---|---|
| `GET /v1/wallet` · `GET /v1/wallet/transactions` | customer | Balance, limits, refund setting, statement, seller COD summary |
| `POST /v1/wallet/topups` (Idempotency-Key) | customer | Start a gateway checkout that credits the wallet once verified |
| `PUT /v1/wallet/settings` | customer | `refund_to_wallet`: card refunds go instantly to the wallet |
| `GET /v1/orders/{id}/payment-options` | customer | Card / wallet / pay on delivery, each with `available` and a `reason` |
| `POST /v1/orders/{id}/checkout` `{"provider": "wallet" \| "cash"}` | customer | Pay from the wallet (instant) or choose pay on delivery (server checks eligibility) |
| `GET /v1/seller/balance` | customer | Cash-on-delivery money collected for you, payouts, statement |
| `POST /v1/seller/payouts` · `POST /v1/seller/move-to-wallet` (Idempotency-Key) | customer | Withdraw COD money to a bank account (finance pays) or move it to the wallet |
| `POST /v1/rider/deliveries/{id}/deliver` `{"code", "cash_collected"}` | rider | `cash_collected: true` is required when the order has cash to collect |
| `GET /v1/admin/cash` | finance | Cash held per rider, wallet and seller balances |
| `POST /v1/admin/riders/{uid}/cash-remittances` (Idempotency-Key) | finance | Record a hand-in (bank transfer, cash deposit) or deduct from earnings |
| `GET /v1/admin/seller-payouts` · `POST /v1/admin/seller-payouts/{id}/decision` | finance | Review seller withdrawals; paid needs the bank reference |
| `PUT /v1/admin/customers/{uid}/pay-on-delivery` | support | Turn pay on delivery off/on for a customer (audited) |

Parcel quotes accept `cod_amount_kobo`; the breakdown then includes `cod_fee_kobo`. Rider order views include
`payment_method` (`cash` | `prepaid`) and `collect_cash_kobo`. `GET /v1/config/public` adds `wallet`,
`pay_on_delivery` and `cash_on_delivery` limits.

Parcel orders are ordinary orders with `vertical: "parcel"` and a `parcel` object (pickup/drop-off contacts,
size, contents); they skip the merchant (`paid → ready_for_pickup`) and are cancellable with a full refund until a
rider is assigned. `GET /v1/config/public` also returns `cities`, `fees_text` (how the fees work now, with the current rates, for the help
pages and Yummy), `cash_on_delivery.fee_text`, `demo_shops` (the shops are invented: search engines are told to leave them
out) and the `support` contacts (`whatsapp`, `phone`, `email`, `hours`). A contact that is not set up yet is an empty string, and the apps show it as "coming soon".
`placeholders` is true while any of the three is missing, for app builds from before 2026-11-21 that read only that
flag.

## Maps and location (Google Maps Platform, see [GOOGLE_MAPS.md](GOOGLE_MAPS.md))

All Google calls happen inside the API with a server key; without a key the same endpoints answer from the
neighbourhood table and straight-line estimates. Responses say which: `provider` / `source` is `google`, `local`
or `estimate`, and `precision` is `rooftop`, `street`, `area` or `approximate`.

| Method & path | Who | Purpose |
|---|---|---|
| `GET /v1/places/autocomplete?q=&session=&lat=&lng=&city=` | signed in | Address suggestions in Nigeria, biased to the user; `session` groups one search for billing |
| `GET /v1/places/details?place_id=&session=` | signed in | The chosen place: address, pin, area, city, plus `serviceable` and `zone` |
| `GET /v1/places/reverse?lat=&lng=` | signed in | "Use my location": the device's own fix with the nearest address or neighbourhood |
| `GET /v1/delivery/estimates?restaurant_ids=&lat=&lng=` | signed in | Up to 10 kitchens: road distance, travel and arrival minutes, delivery fee, `delivers`, `source` |
| `GET` · `PUT /v1/partner/restaurants/{id}/location` | restaurant owner/manager | The kitchen's pin and address; checked against the address (422 with `suggested_location`, or `confirm_pin: true`); moves over 2 km and radius changes are staff-only; audited |
| `GET /v1/admin/riders/live` | dispatch | Online riders for the operations map; idle riders only have an area-level position |
| `GET /v1/admin/maps/status` | config readers | Provider, routes mode, traffic-aware, requests today and the daily cap |

`GET /v1/orders/{id}/tracking` now returns `rider_location`, `eta_minutes`, `eta_source` and `route_polyline`
(current leg, Google encoded polyline) only while a rider is on that delivery, plus `pickup_location` and
`dropoff_location`. `POST /v1/rider/location` is refused with `invalid_transition` (409) while the rider is
offline. Quotes and parcel quotes include `road_distance_km` and `route_source`; delivery fees use the measured
road distance when Google answered. The places endpoints share the `places` rate limit (40 burst, 0.5/s per user).

## Interstate waybill (phase 3, [ADR-0015](adr/0015-interstate-waybill.md))

| Method & path | Who | Purpose |
|---|---|---|
| `GET /v1/waybill/origins` | public | Cities you can send from: home pickup yes/no, drop-off hubs |
| `GET /v1/waybill/destinations?origin=` | public | Where a city sends to: from-price, transit days, door delivery or collection hubs, carrier |
| `POST /v1/waybills/quotes` · `GET /v1/waybills/quotes/{id}` | customer | Price a waybill and get the expected dates. Inputs: route, pickup or drop-off, door or collection, sender, recipient, size, weight, category, declared value, cash on delivery |
| `POST /v1/waybills` (Idempotency-Key) | customer | Book from a quote (re-priced; `price_changed` if it moved). Returns the order with `waybill.tracking_code`. Pay with `POST /v1/orders/{id}/checkout`, by card or wallet only |
| `GET /v1/track/{code}` | public, rate-limited per client address | Route, step, milestones, places, expected dates, collection point; **no names, phones or addresses** |
| `GET /v1/admin/hubs` · `GET /v1/admin/hubs/{hub_id}/board` | `hubs:operate` (hub agents, operations) | Hubs; the board lists packages expected, in the hub, departed and arriving |
| `POST /v1/admin/waybills/receive` · `…/depart` · `…/arrive` · `…/collect` | `hubs:operate` | Scan in at the origin hub, send a batch with a trip reference, mark arrival, hand over against the recipient's collection code |
| `GET` · `PUT /v1/admin/config/logistics` | `config:read` / `config:write` | The network (cities, hubs, carriers, lanes and their prices); versioned and audited |
| `POST /v1/admin/carriers/{carrier_id}/payouts` (Idempotency-Key) | finance (`payouts:approve`) | Record a bank payment to a carrier (at most what is owed) |

Waybill fields in other responses:

- Orders with `vertical: "waybill"` carry a `waybill` object (tracking number, hubs, parties, stage, milestones,
  expected dates) and `progress.steps`, the five step labels.
- The breakdown adds `linehaul_fee_kobo` and `pickup_fee_kobo`.
- Rider views of waybill jobs carry `leg_kind` (`first_mile` | `last_mile`) and `hub_handover` (first-mile jobs end
  with hub staff, not with a code).
- `GET /v1/admin/cash` adds `carriers` and `totals.carrier_balances_kobo`.
- Customer order lists never include rider jobs. Rider jobs cannot be checked out, cancelled or disputed.

## Plus, rewards and group orders (phase 4, [ADR-0016](adr/0016-plus-rewards-group-orders.md))

| Method & path | Who | Purpose |
|---|---|---|
| `GET /v1/plus` | customer | The plan (price, benefits) and my membership (until when, auto-renew, savings, `can_renew`) |
| `POST /v1/plus/subscribe` (Idempotency-Key) `{"provider", "auto_renew"}` | customer | Join or renew. `provider: "wallet"` is instant; otherwise it returns a hosted checkout. Paying again works only in the last 7 days of a period |
| `PUT /v1/plus/auto-renew` `{"auto_renew"}` | customer | Renew from the wallet each period, or cancel at the end of it |
| `GET /v1/rewards` · `GET /v1/rewards/vouchers` | customer | Yummy points, redeem steps, personal vouchers, referral code, history |
| `POST /v1/rewards/redeem` (Idempotency-Key) `{"points"}` | customer | Turn points into a personal voucher (in steps, e.g. 500 points = ₦500) |
| `POST /v1/rewards/referral` `{"code"}` | customer | Apply a friend's code (new customers, once): a welcome voucher at once |
| `GET /v1/group-orders` · `POST /v1/group-orders` | customer | My group orders · start one at a Food or Beauty store (delivery address, `split_mode` `each` or `host`) |
| `POST /v1/group-orders/join` `{"code"}` | customer (rate-limited) | Join with the 6-character code |
| `GET /v1/group-orders/{id}` | members | Members, everyone's items (live prices), shares, my share, what is still unpaid, pay-by time |
| `PUT /v1/group-orders/{id}/lines` · `…/ready` · `…/settings` | members (settings: host) | Replace my items · I'm done · who pays |
| `POST /v1/group-orders/{id}/lock` · `…/unlock` · `…/cancel` · `DELETE …/members/{uid}` | host (leave: the member) | Manage the cart; cancelling after ordering refunds every paid share |
| `POST /v1/group-orders/{id}/checkout` (Idempotency-Key) | host | One quote and one order for everyone (host's address, voucher, Plus); shares from `split_bill` |
| `POST /v1/group-orders/{id}/pay` (Idempotency-Key) `{"provider", "cover_rest"}` | members | Pay my share by card or wallet, or (host) pay everything still unpaid |
| `GET /v1/admin/growth` | analytics (finance, operations, marketing, admin) | Plus members and revenue, points outstanding, referrals, reward vouchers |
| `GET` · `PUT /v1/admin/config/growth` | `config:read` / `config:write` | Points, referral and group-order settings (versioned, audited); the Plus plan is part of `/v1/admin/config/pricing` |
| `POST /internal/jobs/renew-plus` | Cloud Scheduler | Daily wallet renewals and low-balance reminders |

Related fields in other responses:

- Quotes and orders carry `breakdown.plus_savings_kobo`.
- Orders placed from a group carry `group_order_id`.
- `GET /v1/config/public` adds `plus`.
- Split-bill orders refuse `POST /v1/orders/{id}/checkout` and pay on delivery: each member pays through
  `/group-orders/{id}/pay`.

## Rules since the platform audit (24–25 Dec 2026)

**Orders**

- An order from a shop with `scheduled_for` is paid online when it is placed and waits in `paid`; the shop gets it in
  time to prepare it (its preparation time and the trip before the chosen time). If the timer is lost,
  `POST /internal/jobs/sweep` sends it on (`orders_sent_on`). Pay on delivery is not offered for it, nor
  for a cart above the rider's cash limit.
- Quotes carry `allergy_warnings`: `[{"item", "allergies"}]`, the dishes in the cart that list, or whose text names, an
  allergy saved in the customer's profile. It warns and never blocks.
- A group order that is delivered needs a phone number in its address when it is started (422 without one). A package
  can't go from an address to the same address (422).

**Refunds**

- Until the provider has paid a refund, the order stays `refund_pending`; the provider's answer (its webhook, or asked by
  the sweep: `refunds_resumed`) settles it. `GET /v1/admin/overview` counts `failed_refunds`.
- `POST /v1/admin/refunds/{id}/outcome` `{"made", "note"}` (finance): how a refund the provider never settled turned out,
  as its dashboard shows it. A failed refund can be sent again from the Refunds page.

**Support**

- `GET /v1/support/tickets` gives a person their own tickets with the answer (`resolution`), and nothing else staff see. Answering, or changing an answer, notifies them.
- `GET /v1/admin/support/tickets?status=active` lists every ticket still open, whatever its stage.
- `POST /v1/support/answer-reports` `{"reason": "offensive" | "wrong" | "other", "answer", "question", "channel"}`: a
  customer reports something Yummy wrote, from the chat itself. It becomes a ticket of the kind `ai_answer` with the
  answer and the question, first in line when it is offensive.

**Accounts**

| Method & path | Who | Purpose |
|---|---|---|
| `GET /v1/me/deletion-check` | customer | 204 when the account can be deleted now, else the 409 `DELETE /v1/me` would give. Asked before the chats with Yummy are erased |
| `POST /v1/me/closure-request` | riders, shops, team | Asks customer care to close an account `DELETE /v1/me` refuses ([ADR-0035](adr/0035-account-deletion-and-privacy-policy.md)). Asking twice makes one ticket |

**Riders**

| Method & path | Who | Purpose |
|---|---|---|
| `POST /v1/rider/emergency` `{"description", "lat", "lng", "location_age_seconds"}` | rider | The alert goes out at once, with the last known position; its age is counted by the phone |
| `PUT /v1/rider/emergency/{ticket_id}/location` | the same rider | Where they are now, sent when the phone has it |
| `GET /v1/admin/emergencies` | support, operations | Alerts still open: every Command Centre page shows them and sounds an alarm |
| `GET /v1/rider/banks` · `PUT /v1/rider/bank` | rider | The bank account withdrawals are paid into; saving it answers with the name the bank has on the account, and tells the rider so a change they did not make is noticed. `POST /v1/rider/payouts` answers 422 without a saved account |

- A rider sees a job's exact drop-off address and the customer's phone only from accepting it until it is done; an offer
  shows the area. A rider is never offered their own order. An offline rider with a delivery in hand still sends their
  position until it is done.
- The rider's cash limit counts the cash held and the cash still to be collected on the jobs in hand.
- An order whose shop is ready much later than the rest of its trip becomes an offer of its own.

**Switches** ([ADR-0036](adr/0036-switches-and-audit-rules.md)): `GET /v1/admin/flags` lists `pay_on_delivery`,
`wallet_topups` and `pharmacies` with their name, state and meaning; `PUT /v1/admin/flags/{key}` `{"enabled"}` opens or
closes one (404 for any other name). `GET /v1/config/public` gives the states in `features`, and `wallet.topups`. The last
two start closed on staging and production.

- Pharmacies closed: they are in no list, search or category, `GET /v1/services` marks them `"coming_soon"`, a quote
  answers 409 and opening the shop for orders 422.
- Wallet top-ups closed: `POST /v1/wallet/topups` answers 422; what is in a wallet can still pay for orders.

**Prices, promo codes and commission**

| Method & path | Who | Purpose |
|---|---|---|
| `PUT /v1/admin/config/pricing` | `config:write` | Every fee, commission, rider payment and package price. Settings no order could be priced with are refused in plain words (422): a lowest fee above the highest one, a package size without a price |
| `PUT /v1/admin/config/growth` | `config:write` | 409 when someone else changed the rewards settings since the page was opened |
| `GET /v1/admin/vouchers` | `promotions:manage` | Promo codes, the ones in use first. Customers' personal vouchers are not among them |
| `PUT /v1/admin/vouchers/{code}` | `promotions:manage` | Adds or changes a code (audited; how often it was used is kept). 422 for a code with spaces or under 3 characters, more than 100%, an end before the start, dates without a time zone, or a code a shop pays for without naming the shop; 409 for a customer's personal voucher |
| `GET /v1/admin/vouchers/shops` | `promotions:manage` | The shops by name and area, to pick one for a code; nothing else about them |
| `PUT /v1/admin/restaurants/{id}/commission` `{"commission_bps", "reason"}` | super administrator | A shop's own commission, 0 to 50%, for all branches of the business; `null` goes back to the general one. Orders already made keep theirs (audited) |

**Search** (`GET /v1/search`) looks for every word as typed and its beginnings down to half its length: "jolof" finds
jollof, "paracetamol" no longer finds "party".

**Shop statements** (`POST /v1/admin/settlements/generate`): `period_end` can't be in the future (422), because what is
earned after a statement was made would be on no statement. The Command Centre offers whole days that are over. The list
gives the shop's name and the bank account to pay into (last four digits).

## Notifications on phones ([ADR-0037](adr/0037-phone-notices.md))

| Method & path | Who | Purpose |
|---|---|---|
| `POST /v1/me/devices` `{"installation_id", "app": "customer" \| "rider", "platform": "android" \| "ios"}` | signed in | This phone may be sent my notifications. The apps say so at every start and sign-in, and when they come back to the front; a phone belongs to whoever did last |
| `POST /v1/me/devices/forget` `{"installation_id"}` | signed in | Signing out, or notifications switched off: no more to this phone |
| `POST /v1/me/devices/problem` `{"app", "platform", "reason"}` | signed in | Google gives the app no address on this phone, so notifications cannot reach it: the reason goes to our log |

- `installation_id` is what `FirebaseMessaging.onRegistered` gives the app: the Firebase installation ID. Only phones with
  Google Play services from before March 2026 may give an old-style registration token there; it works too.
- The message a phone gets carries `kind`, `note_id` and what it is about (`order_id`, `assignment_id`, `ticket_id`…) in
  `data`. The kinds are in `domain/notices.py`.
- `GET /v1/me/export` lists the phones; `DELETE /v1/me` erases them.

## Yummy on WhatsApp (phase 5, [ADR-0017](adr/0017-assistant-on-whatsapp.md))

| Method & path | Who | Purpose |
|---|---|---|
| `GET /v1/me/whatsapp` | customer | Whether WhatsApp ordering is on, the business number, and my linked number (masked, e.g. `+234 801 ••• 1111`) |
| `POST /v1/me/whatsapp/link-code` | customer (5 an hour) | A 6-digit code (single use, 10 minutes) and a `wa.me` link that pre-fills `LINK 123456` |
| `DELETE /v1/me/whatsapp` | customer | Disconnect my number (sending `STOP` on WhatsApp does the same) |
| `GET /v1/webhooks/whatsapp?hub.mode=&hub.verify_token=&hub.challenge=` | Meta | Webhook verification: echoes the challenge when the verify token matches; 404 while WhatsApp is off |
| `POST /v1/webhooks/whatsapp` | Meta | Incoming messages. `X-Hub-Signature-256` must match (HMAC-SHA256 of the raw body with the app secret), else 401. De-duplicated by message id and queued |
| `POST /internal/tasks/whatsapp-message` | Cloud Tasks | Handles one message: link codes, `STOP`, `HELP`, shared locations, and the chat with Yummy |
| `GET /v1/dev/whatsapp` · `POST /v1/dev/whatsapp/{number}/send` · `GET /v1/dev/whatsapp/{number}/messages` | local and test only | WhatsApp simulator: sends signed fake webhooks (text, button taps, locations) and shows the sandbox replies |

Related fields in other responses:

- Orders and support tickets that Yummy creates in a WhatsApp chat carry `channel: "whatsapp"`. Yummy in the app and
  on the website still uses `ai_agent`. `POST /v1/orders`, `POST /v1/parcels`, `POST /v1/waybills` and
  `POST /v1/support/tickets` accept the new value.
