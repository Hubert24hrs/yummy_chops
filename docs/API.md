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
| Errors | `{"error": {"code", "message", "details", "request_id"}}` with stable codes (`price_changed`, `quote_expired`, `invalid_transition`, `voucher_invalid`, `out_of_delivery_area`, `rate_limited`, …). `message` is written for the person who reads it, also when a form was filled in wrongly (422 `validation_failed`, the fields in `details.errors`). After a failure that nobody expected (500 `internal_error`) it ends with the first 8 characters of `request_id`: in the server's log (Cloud Logging) search for `jsonPayload.request_id:"those characters"` |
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
| `GET /v1/restaurants?vertical=food\|pharmacy\|beauty\|grocery\|market\|all&city=&category=&pickup=` | public | Merchants for a service; cards carry `vertical`, `city`, `promotions` (each with its `code`, `label` and `min_subtotal_kobo`, what the order has to come to) and, for market shoppers, `badge: "Shopper"`. Filters: `open_now` (takes orders now: not one that has paused), `min_rating` (1–5), `price_level` (1–4, may be repeated), `max_km` and `max_minutes` (count only with `lat` and `lng`), `ids` (favourites, comma separated); `sort=eta` puts the soonest first ([ADR-0045](adr/0045-choosing-food.md)) |
| `GET /v1/search?q=&vertical=&city=` | public | Dishes/products and stores; each hit carries its `vertical` |
| `GET /v1/cities` · `GET /v1/places/areas?city=` · `GET /v1/places/resolve?q=` | public | Launch cities and neighbourhood centres for addresses without a map pin |
| `POST /v1/parcels/quotes` · `GET /v1/parcels/quotes/{id}` | customer | Price a package delivery (same city, size, contents, optional `scheduled_for`) |
| `POST /v1/parcels` (Idempotency-Key) | customer | Create the parcel order from a quote; pay with `POST /v1/orders/{id}/checkout` |
| `GET /v1/me/order-summary` | customer | Paid orders, total spent (net of refunds; of a bill that friends split, their own share), per service, this month, favourite store |

The six services and their names are in [ADR-0025](adr/0025-six-services.md). Shops that sell by the aisle
([ADR-0018](adr/0018-groceries-pharmacy-market.md)):

- A pharmacy, supermarket (Shop & Groceries) or market shopper (Buy Foodstuff) is a merchant with `vertical`
  `pharmacy`, `grocery` or `market`. `GET /v1/restaurants/{id}` returns its aisles as `sections`.
- `group_orders` on `GET /v1/restaurants/{id}` says whether friends can order together there: at restaurants and beauty
  shops, as long as our team has it switched on (`/v1/admin/config/growth`).
- `avg_prep_minutes` on `GET /v1/restaurants/{id}` is what customers can count on: the shop's own word, or what it needed
  lately when that was longer. The shop reads both (`avg_prep_minutes`, `measured_prep_minutes`) under `/v1/partner`.
- Products carry `unit_label` (size or market measure), `brand`, `emoji` and `is_available` (stock). `stock_left` is a number when the
  shop counts them and few are left (10 or fewer), else null.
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

## Paying ([ADR-0038](adr/0038-everything-paid-in-the-app.md))

Everything is paid on the payment provider's page: card, bank transfer or USSD. `POST /v1/orders/{id}/checkout`,
`POST /v1/checkouts` (a mixed cart), `POST /v1/plus/subscribe` and `POST /v1/group-orders/{id}/pay` answer with the
page's address (`authorization_url`) and the payment's `reference`; `POST /v1/payments/verify` `{"reference"}` asks the
provider how it ended. Nothing reaches a shop or a rider before that.

- `provider` is optional and picks a gateway. Any other word (`wallet` and `cash`, from apps before ADR-0038) gets 422:
  "Orders are paid by card, bank transfer or USSD now. Please update the app."
- `cod_amount_kobo` above 0 in a package or waybill quote gets 422: riders do not collect money from the sender's
  buyer.
- `POST /v1/rider/deliveries/{id}/deliver` takes the customer's `code` and nothing else.
- `GET /v1/admin/carriers/balances` (finance): what each carrier is owed for the long haul of waybills.
- A refund goes back the way the customer paid (more under "Refunds and the books"). `needs_attention` is a refund the
  provider holds until it knows the customer's bank account; `called_off` one whose money the customer's bank took back meanwhile.

## Reliable orders ([ADR-0040](adr/0040-reliable-orders.md))

Everybody gets their own view of an order; what can be done with it now is in `actions` (for the team: `moves`), so clients
do not repeat the rules.

| Method & path | Who | Purpose |
|---|---|---|
| `GET /v1/orders/{id}` | customer | Also `actions` (`pay`, `cancel`, `edit_instructions`, `reorder`, `review`, `report_problem`, `not_received`), `cancel_note`, `cancellation` (`by`, `text`), `rider` (`name`, `phone` while they have the order, `vehicle`), `waiting` (still looking for a rider), `late`, `estimated_delivery_at` (kept up to date) and `promised_delivery_at` |
| `GET /v1/orders/{id}/events` | customer, shop, rider, team | The history: `kind` (`step` or `note`) and `text`, ready to show |
| `GET /v1/admin/orders/{id}` | `orders:read_all` | Also `moves` (the steps that are possible, with `needs_confirmation`), `rider_actions` (`choose`, `take_off`) for those with `dispatch:manual`, `requests` (what was written to us about the order) for those with `support:manage`, and `events` with the same `kind` and `text`, the `reason` and `by_name` (who of the people it was) |
| `GET /v1/admin/orders?status=&code=&before=&limit=` | `orders:read_all` | The newest first. `code`: the one order with this code, tracking number or id, whatever its status (`[]` when there is none); `before`: the page after the last one's `created_at` |
| `GET /v1/rider/deliveries?…` | rider | `can_collect`: whether they can take it with them now; `scheduled_for`: for a package, when its sender wants it to be collected (a rider is called half an hour before); `restaurant_phone`; `called_back` with `called_back_text`: the package goes to the hub instead. `active=false`: the last hundred that are over, the newest first; they carry `delivered_at`, and `earned_kobo`: what is on our books for the rider (0 until it is booked, a moment after the delivery, and for a job that ended early and paid nothing) |
| `GET /v1/orders/{id}/tracking` | customer, team | Also `phase` (`to_shop`, `at_shop`, `to_you`), `rider`, `estimated_delivery_at`; `eta_minutes` counts down between two positions, and is null when nothing was heard of the rider for some minutes. For the rider the customer's place is there while they are on the job |
| `PATCH /v1/orders/{id}/instructions` `{"instructions"?, "contact_phone"?}` | customer | Until it is delivered; the rider is told |
| `POST /v1/partner/restaurants/{id}/orders/{order}/more-time` `{"minutes", "ready_by"?}` | shop | Moves the time it is ready and the arrival, tells the customer and the rider; `shops.more_time_max_minutes` at most in all. With `ready_by`, the time that was on the shop's screen, a second press adds nothing |
| `POST …/orders/{order}/ready` `{"checked_lines"?}` | shop | Ready to collect; which lines were ticked while packing |
| `POST …/orders/{order}/reject` `{"reason", "sold_out_item_ids"?}` | shop | Also after accepting, until a rider has it: the customer gets everything back and those items are switched off |
| `POST /v1/rider/deliveries/{id}/arrived` `{"where": "shop"\|"door"}` | rider | Tells the shop or the customer. Being at the shop is also noticed by position |
| `POST /v1/rider/deliveries/{id}/pickup` `{"code"?, "at"?}` | rider | 409 `not_ready` before the shop pressed Ready (when `riders.pickup_needs_ready`), or while the customer is asked about something that is sold out. 422 `incorrect_code` with what to do about it; none at all uses up no try. `at`: when it was tapped, for a phone without a connection |
| `POST /v1/rider/deliveries/{id}/report` `{"kind", "note"?}` | rider | `shop_not_ready`, `shop_closed`, `customer_unreachable`, `wrong_address`, `customer_refused`, `other`: an alert for the team; the answer says what to do next |
| `POST /v1/rider/offers/{id}/decline`, `POST /v1/rider/deliveries/{id}/unassign` | rider | `reason_code`, also `reason` in their own words. A job that is not theirs any more: 409 `not_your_delivery` |
| `POST /v1/orders/{id}/dispute` `{"reason"?}` | customer | "I did not receive it": the order goes under review, and a request with their words is opened (`GET /v1/support/tickets`). Said again while it is under review, the words are added to it |
| `GET /v1/admin/alerts` · `POST /v1/admin/alerts/{id}` `{"status"?, "note"?}` | support, operations; finance for money | What needs a person now, the most urgent first; "I'm on it", "Solved". One that was taken or solved and whose reason is still there is open again after a while without another word ([ADR-0040](adr/0040-reliable-orders.md)) |
| `GET /v1/admin/audit?resource_type=&resource_id=&actor_id=&since=&until=&limit=` | `audit:read` | Who did what, the newest first (500 at most). `since` and `until` are times with a time zone; `until` itself is not part of it. For `resource_type=order` with its id also what was done with its payments and refunds. New settings (prices, limits, the waybill network, points, a promo code) carry `details.changes`: `[{"field", "before", "after"}]`, only what is different |
| `POST /v1/admin/incidents` `{"title", "description", "priority", "order_id"?}` | support, operations | An alert opened by a person |
| `POST /v1/admin/orders/{id}/assign-rider` `{"rider_uid", "reason"?, "override"?}` | `dispatch:manual` | Also changes the rider before pickup. 409 `rider_not_suitable` with `details.problems`; `override` for a second yes |
| `POST /v1/admin/orders/{id}/unassign-rider` `{"reason"}` | `dispatch:manual` | Takes the rider off and looks for another one |
| `POST /v1/admin/orders/{id}/transition` | `orders:intervene` | Only steps in `moves`; `delivered` needs `confirmation` (`kind`: `code`, `called_customer`, `customer_message`, `photo`) |
| `GET` · `PUT /v1/admin/config/operations` | `config:read` / `config:write` | The limits: how long shops may take to answer, when riders are called, when alerts open; versioned (409 `version_conflict`) and audited |

A rider who repeats a step gets the order as it is now. One who sends a step for an order that went to somebody else gets
409 `not_your_delivery`, and the team gets an alert.

## Something is sold out after the order ([ADR-0046](adr/0046-sold-out-after-the-order.md))

| Method & path | Who | Purpose |
|---|---|---|
| `POST /v1/quotes`, `POST /v1/group-orders/{id}/checkout`, `PATCH /v1/me/profile` | customer | `if_unavailable`: `ask`, `remove` or `cancel`. Left out, it is what they chose the last time (`ask` at first) |
| `POST /v1/partner/restaurants/{id}/orders/{order}/changes` `{"line", "item_id", "quantity", "replacement"?, "same_price"?, "note"?, "sold_out"?, "id"?}` | shop, also kitchen staff; operations for them | While `actions.change_items`. `line` is the place in `lines`, `replacement` is `{"item_id", "selections"?}` from the same menu, `sold_out` also takes the thing off the menu, `id` (made by the page) makes a second tap harmless. 422 `dearer_replacement` with `details.difference_kobo`, unless `same_price`: then the shop gives the difference |
| `DELETE …/orders/{order}/changes/{change}` | the same | It is there after all, while the customer has not decided. When the report took it off the menu, it is back on it, with as many as before |
| `POST /v1/orders/{id}/changes/{change}` `{"answer": "accept" \| "remove" \| "cancel_order"}` | the order's customer, in a group the host | Answers with the order as it is now. 409 `already_decided` with `details.state` |

An order has `changes`, the oldest first: `name`, `quantity`, `replacement`, `allergies`, `note`, `state` (`waiting`, `accepted`, `removed`,
`order_cancelled`, `withdrawn`), `answer_by`, `answered_by` (`customer`, `rule`, `nobody`, `shop`), `refund_kobo` and `text`, ready to show. While it is
`waiting` the customer also gets `choices`: each `answer` that is possible, with the `refund_kobo` it brings. `lines` and `breakdown` are always what the
order is now. `ready` and `pickup` get 409 while a question is open; the rider sees `customer_is_choosing`. The time to answer is
`changes.answer_minutes` in the operations settings.

## Refunds and the books ([ADR-0041](adr/0041-refund-rules-and-daily-check.md))

| Method & path | Who | Purpose |
|---|---|---|
| `GET /v1/orders/{id}/refunds` | whoever paid (each member of a split bill sees their own) | `amount_kobo`, `requested_at`, `completed_at`, `status` (`reviewing`, `on_the_way`, `needs_details`, `paid_back`, `declined`) and `text`: what happens next and by when, ready to show |
| `POST /v1/orders/{id}/refunds/{refund}/bank-details` `{"bank_code", "account_number", "confirm"?}` | the same person, only while it `needs_details` | Without `confirm`: the name the bank has for this account. With it: the refund goes there. Answer `{"bank_name", "account_name", "sent"}` |
| `GET /v1/banks` | signed in | Banks for that form: `[{"code", "name", "also"?}]`. `also`: other names people look for it by ("GTBank") |
| `GET /v1/admin/orders/{id}/refund-proposal?reason_code=&lines=0:1,2:1` | `refunds:request` | What the rules give back for a reason and for these items (`line:quantity`), what is left of each part and item, and the reasons to choose from with their words. `why_not`: why nobody can ask for money back now (another refund of the order is not finished yet, it is not paid yet, everything was given back already, it has to be stopped first); then nothing is left, and there is nothing to send |
| `POST /v1/admin/orders/{id}/transition` · `PATCH /v1/admin/support/tickets/{id}` | as before | Take `reason_code` and `lines`; `liability` follows the rule when it is left out |
| `GET /v1/admin/refunds` · `POST /v1/admin/refunds/{id}/decision` · `…/retry` | finance (`refunds:approve`) | Rows carry `order_code`, `reason_code`, `reason_label`, `parts`, `lines` and the `things` they are about by name, `others` (every other refund of this order that was not refused), who asked and who decided by name, our `decision_note` and the provider's own `provider_note`. The person who asked can't agree to it (403 `own_request`) unless nobody else on the team may. Trying again asks the provider about every attempt before. `decision` takes `provider_refund_id` as well: the refund was made on the provider's own pages already, under this number. The provider has to confirm it (422 otherwise), and nothing is sent |
| `POST /v1/admin/refunds/{id}/outcome` `{"made", "note", "provider_refund_id"?}` | finance | The provider is asked first, and its answer counts. 409 `still_running` while it is not finished; 422 for a number that belongs to another payment or amount. Also for one that `failed` because somebody had made it on the provider's own pages: then with its number there. When only a part was given back there, that part and the rest become refunds of their own, the rest is sent, and the answer is the one that still has to arrive |
| `POST /v1/admin/refunds/{id}/bank-details` | finance | As the customer's form, for a customer who told us |
| `GET /v1/admin/payments?status=&limit=` | finance (`payments:read`) | The newest first, each with `orders`: `[{"id", "code"}]`. A cart with several shops is one payment with all its orders, followed by one row for each order's share: `part_of` is the reference of the whole one, and the same money |
| `POST /v1/admin/payments/{id}/refund` `{"reason", "amount_kobo"?}` | support, operations, finance | Asks for the money of a Yummy Chops Plus period to go back: all that is left, or a part. The refund (without an order) waits for finance as every other one does. 422 for a payment of an order |
| `POST /v1/admin/payments/{id}/resolve` `{"action": "accept"\|"refund", "note"}` | finance | A `flagged` payment: take it (only when it is exactly right) or give back what arrived (`received_kobo`). One that went back on the provider's own pages is closed with `refund`, and nothing is sent |
| `GET /v1/admin/checks` · `POST /v1/admin/checks` `{"day"}` | `ledger:read` · finance | The daily comparison with the payment provider: what was checked, put right and found (`details`, with the `order_code`; `not_compared`: nobody could compare these payments, which is no difference in the books); check a day of the last 60 again |
| `GET /v1/admin/reports/money?from=&to=` · `/v1/admin/reports/transactions.csv?from=&to=` | `ledger:read` | Income, costs, VAT, refunds and what is owed for a period (`owed_change`, with `customer` for paid orders that are still under way): what came in less what went out is the result, the VAT and what is owed. Every line of the books as a file (366 days at most) |
| `POST /internal/jobs/daily-check` | Cloud Scheduler | Every night, yesterday (and what was missed in the last week) against the provider's lists (`{"days", "checked", "changed", "errors", "differences"}`), the records of shops and riders, and old photos of deliveries. Each step stands alone, here and in `/internal/jobs/sweep`: `steps_failed` counts those that went wrong, and the log says why |

- The refund rules are `refunds.rules` in `GET` and `PUT /v1/admin/config/pricing`: percent of food, delivery and fees per reason,
  `liability`, `auto`, `pay_shop`, `pay_rider`. An order that never arrives always gives everything back (422 otherwise).
- `POST /v1/orders/{id}/checkout` and `POST /v1/checkouts` get 409 `no_longer_available` with `details.items` when the shop has closed
  or something is no longer sold.

## Package Delivery and what the apps ask first

Parcel orders are ordinary orders with `vertical: "parcel"` and a `parcel` object (pickup/drop-off contacts,
size, contents); they skip the merchant (`paid → ready_for_pickup`) and are cancellable with a full refund until a
rider is assigned. `GET /v1/config/public` also returns `cities`, `fees_text` (how the fees work now, with the current rates, for the help
pages and Yummy), `demo_shops` (the shops are invented: search engines are told to leave them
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
| `POST /v1/waybills/quotes` · `GET /v1/waybills/quotes/{id}` | customer | Price a waybill and get the expected dates. Inputs: route, pickup or drop-off, door or collection, sender, recipient, size, weight, category, declared value |
| `POST /v1/waybills` (Idempotency-Key) | customer | Book from a quote (re-priced; `price_changed` if it moved). Returns the order with `waybill.tracking_code`. Pay with `POST /v1/orders/{id}/checkout` |
| `GET /v1/track/{code}` | public, rate-limited per client address | Route, step, milestones, places, expected dates, collection point; **no names, phones or addresses** of people. Who sent it finds the hub's address and hours in the order's `waybill` (`origin_hub_address`, `origin_hub_hours`) |
| `GET /v1/admin/hubs` · `GET /v1/admin/hubs/{hub_id}/board` | `hubs:operate` (hub agents, operations) | Hubs; the board lists packages expected, in the hub, departed and arriving |
| `POST /v1/admin/waybills/receive` · `…/depart` · `…/arrive` · `…/collect` | `hubs:operate` | Scan in at the origin hub, send a batch with a trip reference, mark arrival, hand over against the recipient's collection code |
| `GET` · `PUT /v1/admin/config/logistics` | `config:read` / `config:write` | The network (cities, hubs, carriers, lanes and their prices); versioned and audited |
| `POST /v1/admin/carriers/{carrier_id}/payouts` (Idempotency-Key) | finance (`payouts:approve`) | Record a bank payment to a carrier (at most what is owed); the same bank reference a second time is refused (`409`) |

Waybill fields in other responses:

- Orders with `vertical: "waybill"` carry a `waybill` object (tracking number, hubs, parties, stage, milestones,
  expected dates) and `progress.steps`, the five step labels.
- The breakdown adds `linehaul_fee_kobo` and `pickup_fee_kobo`.
- Rider views of waybill jobs carry `leg_kind` (`first_mile` | `last_mile`) and `hub_handover` (first-mile jobs end
  with hub staff, not with a code).
- Customer order lists never include rider jobs. Rider jobs cannot be checked out, cancelled or disputed.

## Plus, rewards and group orders (phase 4, [ADR-0016](adr/0016-plus-rewards-group-orders.md))

| Method & path | Who | Purpose |
|---|---|---|
| `GET /v1/plus` | customer | The plan (price, benefits) and my membership (until when, savings, `can_renew`) |
| `POST /v1/plus/subscribe` (Idempotency-Key) | customer | Join or renew: returns the payment page. Paying again works only in the last 7 days of a period; a page that is open is given again for 25 minutes. Nothing renews by itself |
| `GET /v1/rewards` · `GET /v1/rewards/vouchers` | customer | Yummy points, redeem steps, personal vouchers, referral code, history (each with the `order_code` and `shop` it came from). `referral.terms` says in one sentence what an invitation brings, with the limit for a month |
| `POST /v1/rewards/redeem` (Idempotency-Key) `{"points"}` | customer | Turn points into a personal voucher (in steps, e.g. 500 points = ₦500) |
| `POST /v1/rewards/referral` `{"code"}` | customer | Apply a friend's code (new customers, once): a welcome voucher at once. That voucher also counts once per phone number, and a promo code as often per phone number as per customer (`per_customer_limit`): `voucher_invalid` (422) on the order, whose number is looked at; on the quote only the account's own number is, because anybody could ask there who has ordered before. Without any number such an order is refused in the same way. A friend's code typed as a voucher is refused with `details.invitation`: the page calls this route then |
| `GET /v1/group-orders` · `POST /v1/group-orders` | customer | My group orders · start one at a Food or Beauty store (delivery address, `split_mode` `each` or `host`); 409 `restaurant_unavailable` when the store does not deliver, or has no pickup |
| `POST /v1/group-orders/join` `{"code", "name"?}` | customer (rate-limited) | Join with the 6-character code. `name` (here and when starting one): what the others call somebody whose account has no name, or another one |
| `GET /v1/group-orders/{id}` | members | Members, everyone's items (live prices; `allergies`: what in one of my own items I told my account that I am allergic to), shares, my share, what is still unpaid, pay-by time; once it is an order, `order.progress` (`step`, `total_steps`, `label`) and `order.estimated_delivery_at` |
| `PUT /v1/group-orders/{id}/lines` · `…/ready` · `…/settings` | members (settings: host) | Replace my items · I'm done · who pays |
| `POST /v1/group-orders/{id}/lock` · `…/unlock` · `…/cancel` · `DELETE …/members/{uid}` | host (leave: the member) | Manage the cart; cancelling after ordering refunds every paid share |
| `POST /v1/group-orders/{id}/checkout` (Idempotency-Key) | host | One quote and one order for everyone (host's address, voucher, Plus); shares from `split_bill`. The cart is locked meanwhile (`409` to whoever changes theirs), and open again when the order can't be made |
| `POST /v1/group-orders/{id}/pay` (Idempotency-Key) `{"provider", "cover_rest"}` | members | Pay my share, or (host) pay everything still unpaid |
| `GET /v1/admin/growth` | analytics (finance, operations, marketing, admin) | Plus members and revenue, points outstanding, referrals, reward vouchers |
| `GET` · `PUT /v1/admin/config/growth` | `config:read` / `config:write` | Points, referral and group-order settings (versioned, audited); the Plus plan is part of `/v1/admin/config/pricing` |
| `POST /internal/jobs/renew-plus` | Cloud Scheduler | Daily: reminds members once, three days before Plus ends (`{"reminded"}`) |

Related fields in other responses:

- Quotes and orders carry `breakdown.plus_savings_kobo`.
- Orders placed from a group carry `group_order_id`.
- `GET /v1/config/public` adds `plus`.
- Split-bill orders refuse `POST /v1/orders/{id}/checkout`: each member pays through `/group-orders/{id}/pay`.

## Rules since the platform audit (24–25 Dec 2026)

**Orders**

- An order from a shop with `scheduled_for` is paid when it is placed and waits in `paid`; the shop gets it in time to
  prepare it (its preparation time and the trip before the chosen time). If the timer is lost,
  `POST /internal/jobs/sweep` sends it on (`orders_sent_on`).
- Quotes carry `allergy_warnings`: `[{"item", "allergies"}]`, the dishes in the cart that list, or whose text names, an
  allergy saved in the customer's profile. It warns and never blocks.
- A group order that is delivered needs a phone number in its address when it is started (422 without one). A package
  can't go from an address to the same address (422).

**Refunds**

- Until every refund of an order has ended, it stays `refund_pending`; the provider's answer (its webhook, or asked by
  the sweep: `refunds_resumed`) settles each one, and the sweep moves on an order that did not hear of it (`refunds_finished`). `GET /v1/admin/overview` counts in `failed_refunds` those that failed or
  that the provider cannot send without the customer's bank details (`needs_attention`), and tells of the payments that were started in the
  last hour (`payments_last_hour`: `started`, `paid`, `failed`). `GET /v1/admin/orders/{id}` lists the order's refunds for those who may ask for one.
- `POST /v1/admin/refunds/{id}/outcome` `{"made", "note"}` (finance): how a refund the provider never settled turned out,
  as its dashboard shows it. A failed refund can be sent again from the Refunds page.

**Support** ([ADR-0042](adr/0042-support-requests.md))

| Method & path | Who | Purpose |
|---|---|---|
| `POST /v1/support/tickets` `{"category", "description", "order_id"?, "lines"?, "payment_reference"?, "role"?, "restaurant_id"?}` | customer, rider, shop | A request. `role` says as what they ask (`customer`, `rider`, `shop`); `lines` are the things of the order it is about (`[{"line", "quantity"}]`). The very same request within ten minutes is the same one. `customer` only for one's own orders (403) |
| `GET /v1/support/tickets?role=` · `GET /v1/support/tickets/{id}` | whoever asked | `reference`, `messages`, `status_label`, `refund` (its step in words), `answer_text` (when we answer) and `can` (`reply`, `photo`, `escalate`, `reopen`, `rate`) |
| `POST …/{id}/reply` `{"text"}` · `…/photos` `{"data"}` · `…/escalate` `{"reason"}` · `…/reopen` `{"text"}` · `…/rating` `{"stars", "comment"?}` | whoever asked | Only what `can` allows now. Photos: JPEG, PNG or WebP as base64, 5 MB each, four at most; read with `GET …/{id}/photos/{number}` |
| `GET /v1/partner/restaurants/{id}/complaints` · `POST …/complaints/{ticket}/reply` `{"text"}` | shop | Complaints about its orders, without who the customer is; the reply goes to our team |
| `GET /v1/admin/support/tickets?status=&category=&restaurant_id=&rider_id=&assigned_to=&overdue=&q=&before=` | `support:manage` | The most urgent first. `rider_id`: what a rider asked, and every request about an order that they carried (about the rider: `category=rider`). `status=active` is everything still open; `q` is a request's number, an order's code or a payment's reference: the requests about that payment and about the orders it paid for (by name: the customers' search); alerts only with `category=operations`, those about money only with `payments:read` |
| `GET` · `PATCH /v1/admin/support/tickets/{id}` | `support:manage` | `status`, `resolution` (an answer), `note` (for the team), `assigned_to` (`me`, somebody from `GET /v1/admin/support/people`, or nobody), `priority`, and the refund fields. For those who may ask for money back also `order_refunds` (every refund of the order, also those asked for elsewhere) and `still_missing` (of the things in the request, what nobody has asked for yet) |
| `GET /v1/admin/support/stats?days=` | `support:manage` | How soon requests were answered and solved, how many in time, the ratings, by kind and by person |
| `POST /v1/admin/customers/search` `{"q"}` | `users:read` | By phone number, email address, order code or the beginning of a name. Without a number on the account, `phone` is the one of their last order. A block that outlived its account is a row without a name, with `blocked: true` |
| `GET /v1/admin/customers/{uid}` | `users:read` | Their last orders, requests, refunds and notices, and whether they are blocked |
| `PUT /v1/admin/customers/{uid}/blocked` `{"blocked", "reason"}` | `orders:intervene` | No new orders: placing or paying one gets 403 `account_blocked` |
| `GET /v1/admin/team` · `POST /v1/admin/team/find` `{"email"}` · `PUT /v1/admin/team/{uid}` `{"roles"}` | `users:manage_roles` | Who is on our team; find an account and set its roles on the team |
| `GET /v1/admin/restaurants/{id}/people` · `PUT …/people/{uid}` `{"role": "owner" \| "manager" \| "staff" \| null}` | `users:manage_roles` | Who works at a shop; `null` takes somebody off. A new role needs an account with a confirmed address (422), a role taken away signs them out |

- `POST /v1/support/answer-reports` `{"reason": "offensive" | "wrong" | "other", "answer", "question", "channel"}`: a
  customer reports something Yummy wrote, from the chat itself. It becomes a ticket of the kind `ai_answer` with the
  answer and the question, first in line when it is offensive.

**Accounts**

| Method & path | Who | Purpose |
|---|---|---|
| `GET /v1/me/deletion-check` | customer | 204 when the account can be deleted now, else the 409 `DELETE /v1/me` would give. Asked before the chats with Yummy are erased |
| `POST /v1/me/closure-request` | riders, shops, team | Asks customer care to close an account `DELETE /v1/me` refuses ([ADR-0035](adr/0035-account-deletion-and-privacy-policy.md)). Asking twice makes one ticket |

**Choosing food, and reaching people** ([ADR-0045](adr/0045-choosing-food.md), [ADR-0044](adr/0044-reaching-people.md))

| Method & path | Who | Purpose |
|---|---|---|
| `GET /v1/me/for-you?city=&lat=&lng=&limit=` | customer | A section like those of `GET /v1/discover/dishes`: what they order again, their favourite shops, the kinds of food they named; `eyebrow` says why. Empty when they switched personalisation off |
| `POST /v1/orders/{id}/reorder` `{"cart_only"?}` | customer | A new price for the same things, with `missing`: the names of what the shop no longer sells. With `cart_only` no price: `restaurant_id`, `restaurant_name`, `vertical`, `lines`, `missing`. When nothing is left: 409 `item_unavailable`, with `cart_only` empty `lines` |
| `PATCH /v1/orders/{id}/instructions` | customer | Also `estate`, `building` and `gate`; an empty text clears a field. Saved addresses have the same three |
| `GET /v1/me/notifications?app=` | signed in | The latest 50 notices, the newest first, with `read_at`; `app` is `customer`, `rider` or `shop` and leaves out what belongs to another one and the offers of a job. A `support` notice has `ticket_id` and `role` in its `data` |
| `GET /v1/me/notifications/unread?app=` · `POST /v1/me/notifications/read` `{"ids"?, "app"?}` | signed in | `{"unread"}`: how many were not opened, counted up to 100. Without `ids` all are read |
| `PATCH /v1/me/profile` `{"notices": {"rewards"?, "email"?, "sms"?, "whatsapp"?}}` | signed in | Only what changes. `notices` in `GET /v1/config/public` says which of e-mail, text messages and WhatsApp exist here |
| `POST /v1/webhooks/calls` `{"caller"}`, header `X-Call-Token` | the phone provider | `{"connect_to", "say"}`: whom to put a caller through to who rang our number, or what to tell them. 404 while masked calls are not set up |

**Shops** ([ADR-0043](adr/0043-shop-and-rider-records.md))

| Method & path | Who | Purpose |
|---|---|---|
| `GET /v1/partner/restaurants/{id}/analytics?days=` | shop | Also `orders` (taken, turned down, not answered, called off, late, wrong), `acceptance_rate`, `keeping_rate`, `late_rate`, `correct_rate`, `accept_minutes`, `prep_minutes`, `reasons`, `complaints`, `reviews`, and `late_tolerance_minutes` (from when on an order counts as late). `gross_sales_kobo` and `commission_kobo` count every order that was brought, also when money went back for it later; `net_earnings_kobo` is what the books say: less what the shop gave back |
| `GET /v1/partner/restaurants` · `GET /v1/partner/restaurants/{id}/menu` | shop | The shops of this account; one of them with its menu. `is_open` and `next_opening_at` say what customers see by the opening hours; a pause is `is_accepting_orders` and `paused_until` |
| `PUT /v1/partner/restaurants/{id}/accepting` `{"accepting", "minutes"?}` | shop | Not taking orders for 15, 30, 60 or 120 minutes; `paused_until` says until when, also to customers |
| `PATCH …/items/{id}/availability` · `PATCH …/option-groups/{group}/choices/{choice}` `{"available", "until"?}` | shop, also kitchen staff | Sold out: `changed` (until somebody changes it) or `today` (back by itself at 5 in the morning) |
| `PUT …/items/{id}/stock` `{"left"}` | shop, also kitchen staff | How many there are: orders take from it, 0 is sold out, `null` means the shop does not count them. More than there is gets 409 with `details.left` |
| `GET /v1/admin/restaurants/{id}/record?days=` | `restaurants:manage` | The score with its parts, and every order that counted with the reason. `GET /v1/admin/restaurants` carries last night's figures as `reliability` (also how many `complaints`) |
| `PUT /v1/admin/orders/{id}/score-exclusion` `{"excluded", "reason"}` | `restaurants:manage` | Leaves an order, and the complaints about it, out of the shop's figures |
| `POST /v1/me/devices` `{"installation_id", "app": "shop", "platform": "web"}` | somebody of a shop | This browser gets the shop's notices |

**Riders**

| Method & path | Who | Purpose |
|---|---|---|
| `GET /v1/rider/record?days=` | rider | How they did: offers, taken, declined, missed, given back, delivered, on time, waiting at shops, complaints, stars |
| `GET /v1/admin/riders/{uid}/record?days=` | `riders:manage` | The same, with the jobs behind it; one with `unseen` ran out while their app was closed and does not count as missed. `GET /v1/admin/riders` carries last night's as `record`, and in both a rider has `kyc_status`: who was turned down is suspended for that, not for something they did |
| `POST /v1/rider/deliveries/{id}/photo` `{"data"}` | rider | A photo of what was handed over, if they want one: while they have the order and up to an hour after. The code is needed all the same |
| `GET /v1/orders/{id}/photo` · `GET /v1/admin/orders/{id}/photo` | customer and rider of the order · team | That photo (`photo_at` in the order says there is one) |
| `POST /v1/rider/emergency` `{"description", "lat", "lng", "location_age_seconds"}` | rider | The alert goes out at once, with the last known position; its age is counted by the phone |
| `PUT /v1/rider/emergency/{ticket_id}/location` | the same rider | Where they are now, sent when the phone has it |
| `GET /v1/admin/emergencies` | support, operations | Alerts still open: every Command Centre page shows them and sounds an alarm. `assigned_to` and `assigned_name`: who of the team is on it |
| `GET /v1/rider/banks` · `PUT /v1/rider/bank` | rider | The bank account withdrawals are paid into; saving it answers with the name the bank has on the account, and tells the rider so a change they did not make is noticed. `POST /v1/rider/payouts` answers 422 without a saved account |

- A rider sees a job's exact drop-off address and the customer's phone only from accepting it until it is done; an offer
  shows the area. A rider is never offered their own order. An offline rider with a delivery in hand still sends their
  position until it is done.
- An order whose shop is ready much later than the rest of its trip becomes an offer of its own.

**Switches** ([ADR-0036](adr/0036-switches-and-audit-rules.md)): `GET /v1/admin/flags` lists the switches with their name,
state and meaning; `PUT /v1/admin/flags/{key}` `{"enabled"}` opens or closes one (404 for any other name).
`GET /v1/config/public` gives the states in `features`. There is one, `pharmacies`, which starts closed on staging and
production. Closed, pharmacies are in no list, search or category, `GET /v1/services` marks them `"coming_soon"`, a quote
answers 409 and opening the shop for orders 422.

**Rider sign-up** ([ADR-0039](adr/0039-riders-one-id-card.md)): `PUT /v1/rider/kyc` `{"id_type"}` says which ID card it
is (`national_id`, `drivers_licence`, `voters_card` or `passport`), `POST /v1/rider/kyc/documents/id_card` `{"data"}`
sends its photo, `POST /v1/rider/kyc/submit` hands it to the team; `GET /v1/rider/kyc` also says `suspended`, whatever became
of the card. `GET /v1/admin/rider-kyc` lists them for the team,
and `POST /v1/admin/rider-kyc/{uid}/decision` `{"approve", "note"}` answers (a note is needed when it is not approved).
`PUT /v1/admin/riders/{uid}/status` `{"status": "active"}` ends a suspension; whose ID card was never checked is `pending` then,
not `active`. A suspended rider who signs up again gets 409, one who goes online 403, both with words that lead to our team.
A rider hears when they are suspended and when that is over, and so do the people of a shop (`PUT
/v1/admin/restaurants/{id}/status`); why is on the audit log only.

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
earned after a statement was made would be on no statement. Without `period_start` each shop's statement starts where its last
one ended, and its first one with the day of its first sale: no day is left out, and none is on two statements. The Command
Centre asks for the last day only, among the whole days that are over. The list
gives the shop's name and the bank account to pay into (last four digits). `net_kobo` is all that the shop is owed on the day
the statement is made and that no other unpaid statement promises; what it earned on days without a statement waits for
theirs. What it has to give back (a refund it bears, a share it had by split payment) is taken off once, on the next statement
that is made, whatever day it fell on. `payable_kobo` in the list is what to transfer for an unpaid statement now: less than
`net_kobo` when the shop has had to give something back since. `POST /v1/admin/settlements/{settlement_id}/paid` takes that as
`amount_kobo` (left out: all of it), and the statement is then for that amount. The list always has every statement that is
still to be paid.

**A payment that the bank sent back** (a wrong or a closed account) after Finance had marked it as paid:
`POST /v1/admin/settlements/{settlement_id}/returned` for a shop, `POST /v1/admin/payouts/{payout_id}/returned` for a rider
(`payouts:approve`; body `{note}`, for a shop also `bank_reference`: the transfer that came back, 409 when another one has been
sent since). The money is owed again, by a posting of its own, and the owner or the rider is told to check
the bank account. A shop's statement is `pending` again and is paid with the reference of the new transfer (the old one is
refused, 409); a rider's withdrawal ends as `failed`, and the rider asks for it again. Money that was never sent can't come back
(409); pressed twice, it came back once.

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
