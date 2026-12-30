# Data Model

Two stores, each with a clear job (ADR-0002):

- **Cloud Firestore** — application data: shops, orders, riders, profiles, requests, notices.
- **Cloud SQL PostgreSQL** — money, idempotency, audit and AI checkpoints. Authoritative for finance.

All timestamps are UTC (`SERVER_TIMESTAMP` in Firestore, `timestamptz` in Postgres). Business logic
that depends on local time (opening hours, "deliver before 8pm") uses `Africa/Lagos`.
All money fields are integers in **kobo** and end with `_kobo`.

## Firestore collections

Only the servers read and write Firestore; its rules refuse everybody else (`firebase/firestore.rules`). The apps and the websites ask the
API, which shows each person their own view ([security.md](security.md)). "Shown to" says who gets something of it that way.

| Collection | Key | Shown to | Notes |
|---|---|---|---|
| `users/{uid}` | uid | owner, our team | roles as in the sign-in token, display info; `staff` and `seen_at` for the team's list; `works_at`, the shops whose news are in their list |
| `customer_profiles/{uid}` | uid | owner; our team, without what they eat or can't eat | dietary preferences, allergies, favourites, consents, `notices` (what they want to hear, [ADR-0044](../adr/0044-reaching-people.md)); `search_names` for finding them by name |
| `customer_profiles/{uid}/addresses/{id}` · `…/receipts/{id}` | auto · order | owner | saved delivery addresses · receipts they printed ([ADR-0019](../adr/0019-receipt-printer.md)) |
| `blocked_customers/{uid}` | uid | our team | who can place no new orders, why and who decided ([ADR-0042](../adr/0042-support-requests.md)) |
| `businesses/{id}` | YCB-… | owner, our team | one owner, one or more branches, the bank account's last four digits ([ADR-0028](../adr/0028-business-branches-and-split-payments.md)) |
| `restaurant_profiles/{rid}` | rid | everybody, while it is active | name, cuisine, rating, opening hours, position (with geohash), limits; `measured_prep_minutes` |
| `restaurant_menus/{rid}` | rid | everybody | the categories in their order |
| `restaurant_verified_pins/{rid}` | rid | nobody | the position that our team confirmed: a shop's own small moves are measured from it |
| `food_items/{itemId}` · `food_customisations/{groupId}` | auto | everybody, while the shop is active | price in kobo, category, tags, allergens, what is left of it · groups of choices |
| `quotes/{id}` · `parcel_quotes/{id}` · `waybill_quotes/{id}` | auto | owner | the server's price for an order, a package, a waybill; deleted some time after they ran out (TTL on `expires_at`) |
| `orders/{orderId}` | auto | customer, shop, its rider, our team; each a view of their own | the state, a copy of prices and names; `lines` and `breakdown` are what the order is now, `changes` what was sold out after it was placed, `change_due_at` when something has to happen with that ([ADR-0046](../adr/0046-sold-out-after-the-order.md)) |
| `orders/{id}/customer_private/codes` | fixed | the customer; our team after writing down why | delivery and pickup codes |
| `order_events/{eventId}` | auto | as the order | append-only history of an order's states and steps |
| `rider_profiles/{uid}` | uid | owner, our team | vehicle, state, rating, last position (rounded while there is no job) |
| `rider_kyc/{uid}` | uid | owner; our team (each look at the card is in the audit log) | sign-up form, which ID card, where its photo is kept, the decision ([ADR-0027](../adr/0027-rider-kyc.md), [ADR-0039](../adr/0039-riders-one-id-card.md)) |
| `rider_banks/{uid}` | uid | owner (last four digits), finance | the account that withdrawals are paid to |
| `delivery_assignments/{id}` | auto | the rider, our team | a job: offered, then accepted, declined, expired, handed back |
| `delivery_tracking/{orderId}` | orderId | customer, our team | the rider's position while the order is on its way |
| `reviews/{id}` | order | everybody, without the name | one per order |
| `vouchers/{code}` (+ `redemptions/{uid}`) | code | whoever may use it; our team | promo codes, gifts and vouchers for points, and how often each customer used one |
| `support_tickets/{id}` | auto | owner, our team; the shop, without the name | requests with their messages, photos and notes ([ADR-0042](../adr/0042-support-requests.md)); alerts of the order watch are category `operations` ([ADR-0040](../adr/0040-reliable-orders.md)) |
| `shop_records/{rid}` · `rider_records/{uid}` | rid · uid | our team | how shops and riders did lately, worked out every night ([ADR-0043](../adr/0043-shop-and-rider-records.md)) |
| `notifications/{id}` | auto | whom it is for | what people were told: kind, text, until when it is worth sending; `ways` it goes out by, `sent` with the time for each, `read_at` |
| `push_devices/{fingerprint}` | hash of the Firebase installation ID | nobody | one app on one phone, and who is signed in there ([ADR-0037](../adr/0037-phone-notices.md)) |
| `platform_configuration/{doc}` | fixed | our team; prices and limits that people need | `pricing` (with the refund rules), `growth`, `logistics`, `operations` |
| `feature_flags/{flag}` | flag | everybody | what is switched on |
| `applications/{id}` | auto | owner, our team | shops and riders who want to join |
| `waybill_tracking/{code}` | tracking number | nobody | leads from a public tracking number to its order |
| `memberships/{uid}` (+ `periods/{payment_id}`) | uid | owner, our team | Yummy Chops Plus: paid until when, one period per payment (`ended_at` when its money went back) |
| `loyalty_accounts/{uid}` (+ `entries/{id}`) | uid | owner, our team | points, invitations; append-only entries |
| `referral_codes/{code}` | code | nobody | leads from an invitation code to its customer |
| `group_orders/{id}` · `group_codes/{code}` | auto · code | its members | one cart of several friends: members, dishes, shares · the code to join |
| `whatsapp_links/{wa_id}` | WhatsApp number | nobody | the linked account, Yummy's thread, what waits for a yes, a shared position ([ADR-0017](../adr/0017-assistant-on-whatsapp.md)) |
| `whatsapp_accounts/{uid}` | uid | owner (part of the number) | the number linked to an account (one number per account, one account per number) |
| `whatsapp_link_codes/{code}` | 6-digit code | nobody | one-time link codes: single use, 10 minutes (TTL on `expire_at`) |
| `whatsapp_messages/{id}` | WhatsApp message id | nobody | so that a message that Meta sends twice counts once; no content (TTL 7 days on `expire_at`) |

Photos (menus, ID cards, requests, deliveries) are files in Cloud Storage; the documents keep only their paths.

Orders carry a `channel`: `app`, `web`, `ai_agent` (Yummy in the app or on the website), `whatsapp` (Yummy on
WhatsApp) or `admin`. Support tickets use the same values, with `phone` in place of `admin`.

Interstate waybills are `orders` with `vertical = "waybill"` and a `waybill` object (tracking number, hubs,
parties, stage, milestones). Their rider jobs are `orders` with `leg_of` / `leg_kind`. The network (cities, hubs,
carriers, lanes) is `platform_configuration/logistics` ([ADR-0015](../adr/0015-interstate-waybill.md)).

Bounded documents: menus are split into item documents; order line items are capped (50); event
history lives in `order_events`, not arrays on the order.

## PostgreSQL tables (`services/api/migrations`)

| Table | Purpose | Mutability |
|---|---|---|
| `financial_accounts` | chart of accounts (code, type, owner) | insert-only (deactivate flag) |
| `financial_transactions` | one business event (payment, settlement, refund, payout) | **append-only** (trigger) |
| `ledger_entries` | debit/credit lines | **append-only** (trigger) + balance constraint trigger |
| `payment_records` | provider payments, status | status updates only, history in `payment_events` |
| `payment_events` | webhook & verification history, dedupe | append-only |
| `refund_records` | refund requests, their reasons and parts, approvals and attempts ([ADR-0041](../adr/0041-refund-rules-and-daily-check.md)) | status updates, audited |
| `check_runs` | the nightly comparisons with the payment provider's lists: how much was compared, what differed | one row per run |
| `restaurant_settlements` | settlement statements | status updates, audited |
| `rider_payouts` | withdrawal requests | status updates, audited |
| `vendor_payouts` | sellers' withdrawals from the time of pay on delivery; not used any more ([ADR-0038](../adr/0038-everything-paid-in-the-app.md)) | — |
| `commission_records` | commission per order | append-only |
| `idempotency_records` | request dedupe (scope, key) | expires (TTL job) |
| `outbox_events` | transactional outbox → Pub/Sub | publish status |
| `audit_events` | who did what, when | **append-only** (trigger) |

The agents service owns a separate database (`gudmeal_agents`) with LangGraph checkpoint tables,
`agent_threads`, `agent_tool_invocations` and `agent_runs` (with tokens and costs).

## Indexes

Firestore composite indexes are declared in [`firebase/firestore.indexes.json`](../../firebase/firestore.indexes.json)
(orders by restaurant + status + created time, by customer + created time, by rider + status; food items by
restaurant + category; restaurants by zone + status + rating). Postgres indexes are part of the Alembic migration.
