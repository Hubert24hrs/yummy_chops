# Payments & Financial Ledger

## Principles

1. **Never trust the client.** A payment is successful only after the API verifies it with the provider's
   verify endpoint and the amount, currency and reference match the server-side payment record.
2. **Money is integer kobo** (`₦1 = 100 kobo`). No floats anywhere in the money path.
3. **Amounts come from the pricing engine**, never from a request body or an LLM.
4. **Idempotency everywhere**: order creation, checkout, refunds and webhook processing.
5. **Append-only double-entry ledger** in PostgreSQL. Corrections are reversing transactions.
6. **Provider-agnostic**: `PaymentProvider` adapter with Paystack (primary) and Flutterwave implementations.
   We do **not** assume marketplace split settlement is available on the merchant account — the platform
   collects, then settles restaurants and riders from the ledger (see ADR-0006).

## Payment flow

| Step | Component | Detail |
|---|---|---|
| Initialize | `PaymentService.initiate` | Creates `payment_records` row (status `initialized`) keyed by idempotency key, calls provider `initialize` with the order total, stores `authorization_url`. |
| Customer pays | Provider checkout | Card / bank transfer / USSD as enabled on the merchant account. |
| Webhook | `POST /v1/webhooks/paystack` | Raw body HMAC-SHA512 with the secret key, compared in constant time with `x-paystack-signature`. Optional source-IP allow-list. |
| Webhook | `POST /v1/webhooks/flutterwave` | `verif-hash` header compared in constant time with the configured secret hash. |
| Dedupe | `payment_events` | Unique `(provider, dedupe_key)`; duplicates return `200` without re-processing. |
| Verify | provider verify API | Re-queried server-side; amount, currency and reference must match. |
| Commit | one Postgres transaction | payment → `succeeded`, ledger entries, outbox event `payment.succeeded`. |
| Fulfil | outbox → Pub/Sub → API | order `pending_payment → paid → submitted_to_restaurant` (idempotent). |
| Client return | `POST /v1/payments/verify` | Same verification path; safe to call any number of times. |

Delayed or missing webhooks are covered by the client-triggered verify call and by the scheduled
reconciliation job (`/internal/jobs/reconcile-payments`) that re-verifies stale `initialized` payments, asks again
about payments that failed during the last day, and carries on refunds that stopped half-way.

## When a payment does not fit

| What happened | What the platform does |
|---|---|
| Another amount or currency arrived than we asked for | The payment is `flagged` and finance gets an alert. They take it as paid (only when it is exactly right) or give back what arrived: `POST /v1/admin/payments/{id}/resolve` |
| Paid after the order was called off, or twice for one order | Found by itself, refunded by itself (`late_payment`, `duplicate_payment`), and the customer is told |
| The bank takes a payment back (`charge.dispute.*`) | An alert at the start, with the day until which the bank wants an answer. When the customer gets the money, it is written down and booked like a refund, in one step |
| A shop closed, or an item was taken off the menu, between ordering and paying | Nothing is charged: 409 `no_longer_available` with the names |

## Refunds ([ADR-0041](../adr/0041-refund-rules-and-daily-check.md))

`requested → approved → processing → succeeded`, and on the way `rejected`, `failed` (can be tried again),
`needs_attention` (the provider waits for the customer's bank details) or `called_off` (the money is not there any more: the
customer's bank took it back meanwhile).

- The `reason_code` picks the rule: which part of the food, the delivery and the fees goes back, who bears it, and whether a
  person has to agree. Rules live in the prices document (`refunds.rules`). `domain/refunds.py` is the only place that turns
  them into amounts.
- The person who asks for a refund is never the one who agrees to it, as long as somebody else on the team may.
- `succeeded` is written only after the provider said so: when we ask because of its message, by its answer to the sweep (which asks
  about a refund an hour after it was sent, and then once an hour), or when finance looks and the provider confirms. A message counts by
  itself only when nothing else explains it, because it names the payment and the amount, not the refund. The order's status, the ledger
  and the customer's notice follow from that one step.
- One refund is one transfer: it is sent under one key. A refund that waits for bank details goes on with them and is never
  replaced by a new one. A failed one that is tried again gets a new number; the old ones stay in `former_numbers`, and the provider is
  asked about all of them first.
- The bank takes a payment back: that is a refund with the reason `chargeback`, booked for what was really left. It counts first for what
  we owed the customer apart from the order, then for its price. A refund that no longer fits is called off; what is still owed of it
  becomes a refund of its own. The shop and the rider of an order that arrives are paid all the same.
- An order with several refunds (a group, a mixed cart, a payment that came twice) goes on when the last of them has ended.
- **Something was sold out** (`item_removed`, [ADR-0046](../adr/0046-sold-out-after-the-order.md)) is no rule and nobody asks for it: the order became
  smaller, and the difference goes back. It stands next to the order's other refunds: they start from the smaller order.

## The daily check

`POST /internal/jobs/daily-check`, every night (`services/money_checks.py`), for yesterday in Nigerian time, and for the days of the
last week whose check could not be finished or never ran:

1. Every payment and refund on the provider's lists is looked up in our books, and the other way round. What the provider
   finished without us hearing of it is finished here too, also a refund that our books call failed.
2. The provider's fee is booked, once per payment.
3. All debits must equal all credits.

The result is a row in `check_runs`. When no check ran for 36 hours, the alert `books_differ` says so. The same alert is opened when the
provider told us of none of a day's payments by itself (three or more: is the webhook address right?), when it does not answer the question
how payments went, and for a finished order that is not on the books after an hour. A difference opens it as well, and it ends when the
day is in order: payments
`missing_at_provider`, `unknown_payment`, `payment_differs`; refunds `unknown_refund`, `refund_differs`, `refund_missing_at_provider`,
`refund_of_another_payment` (the number on our books belongs to another payment), `refunded_twice` (an earlier attempt was made after
all), `refund_by_hand` (made on the provider's own pages); and `books_do_not_balance`, `not_compared`. Finance reads the runs and asks
for a day again with `GET` and `POST /v1/admin/checks`.

**A refund that somebody made on the provider's own pages** is missing on our books, and an alert says so. To put it there, somebody asks for
the same refund on the order's page (for Yummy Chops Plus: at the payment, on the Payments page), and whoever approves it gives its number at
the provider. We ask the provider about that number; it has
to be about the same payment and amount, and then nothing is sent. When ours was sent already and refused (the money had gone back), the
number can be given for the failed refund as well.

## Ledger

Tables: `financial_accounts`, `financial_transactions`, `ledger_entries` (see [data-model](data-model.md)).

- Each `financial_transaction` has ≥ 2 entries; Σ debits = Σ credits (checked in code **and** by a
  deferred constraint trigger in PostgreSQL).
- `ledger_entries` and `financial_transactions` reject `UPDATE`/`DELETE` via triggers.
- Every transaction carries `kind`, `order_id`/`reference`, `idempotency_key` (unique) and actor.

### Chart of accounts

| Code | Type | Meaning |
|---|---|---|
| `cash:paystack`, `cash:flutterwave` | asset | Funds held at the payment provider |
| `cash:bank` | asset | Settlement bank account. Payouts leave it; what the provider transfers into it is not booked yet, nor is VAT that was paid to the tax office |
| `liability:customer_funds` | liability | Paid by customers for orders not yet completed |
| `liability:restaurant:{id}` | liability | Owed to a restaurant |
| `liability:rider:{id}` | liability | Owed to a rider |
| `liability:vat` | liability | VAT collected on platform fees |
| `revenue:commission` | revenue | Commission on food subtotal |
| `revenue:service_fee` | revenue | Service + small-order fees |
| `revenue:delivery` | revenue | Delivery fee minus rider pay |
| `expense:promotions` | expense | Platform-funded discounts |
| `expense:delivery_subsidy` | expense | Rider pay exceeding the delivery fee |
| `expense:refunds` | expense | Refunds absorbed by the platform |
| `expense:compensation` | expense | What a shop, a rider or a carrier is paid for an order that came to nothing through no fault of theirs |
| `expense:provider_fees` | expense | Payment processing fees |
| `liability:carrier:{id}` | liability | Owed to a line-haul carrier for interstate waybills |
| `revenue:waybill` | revenue | Waybill line haul, pickup, door delivery and booking fees (net of VAT) |
| `expense:linehaul` | expense | Carriers' share of waybill line haul |
| `expense:waybill_riders` | expense | Rider pay for waybill pickups and door deliveries |
| `revenue:plus` | revenue | Yummy Chops Plus membership fees (net of VAT) |

A ledger from before [ADR-0038](../adr/0038-everything-paid-in-the-app.md) also has `liability:wallet:{uid}`,
`liability:vendor:{uid}`, `receivable:rider_cash:{uid}` and `revenue:cod_fee`. Nothing is posted to them any more; their
entries stay, because the ledger is append-only.

### Postings

**Payment captured** (total `T`): Dr `cash:<provider>` T / Cr `liability:customer_funds` T.

**Order completed** — with subtotal `S`, commission `K`, restaurant-funded discount `Dr`, platform-funded
discount `Dp`, delivery fee `F`, rider pay `P`, service + small-order fees `V`, VAT `X`:

| Account | Debit | Credit |
|---|---|---|
| `liability:customer_funds` | T | |
| `expense:promotions` | Dp | |
| `liability:restaurant:{id}` | | S − K − Dr |
| `liability:rider:{id}` | | P |
| `liability:vat` | | X |
| `revenue:commission` | | K |
| `revenue:service_fee` | | V |
| `revenue:delivery` / `expense:delivery_subsidy` | (P − F if P > F) | F − P if F ≥ P |

Balanced because `T = S + F + V + X − Dr − Dp`.

**Refund before completion**: Dr `liability:customer_funds` / Cr `cash:<provider>`. The refund for something that was sold out after the order
is always booked like this, also when it is made after the delivery: the completion only ever settled the smaller order.
Whatever had gone back before, from us or from the customer's bank, is our loss at any time: Dr `expense:refunds` / Cr `cash:<provider>`.

**Refund after completion**: Cr `cash:<provider>`, and each part is taken from where the completion put it:

| Part of the refund | Borne by the shop | Borne by Yummy Chops |
|---|---|---|
| Food `f` (its share of the commission `k`, and of a voucher that we paid for `v`) | Dr `liability:restaurant:{id}` f + v − k · Dr `revenue:commission` k · Cr `expense:promotions` v | Dr `expense:refunds` f |
| Delivery | Dr `expense:refunds` | Dr `expense:refunds` |
| Service and small-order fee | Dr `revenue:service_fee` | Dr `revenue:service_fee` |
| VAT | Dr `liability:vat` | Dr `liability:vat` |

So a shop gives back what it earned on the food, not our commission on top. Refunds from before the parts were kept (migration
0008) are one amount: Dr `liability:restaurant:{id}` or `expense:refunds`.

**Paid all the same** (an order that ended early, not through the shop's or the rider's fault): Dr `expense:compensation` / Cr
`liability:restaurant:{id}`, `liability:rider:{id}`, when the refund is agreed to, once for an order. With this entry, and never before it,
the shop and the rider hear how much they are paid. When the order arrives after all, the same entries go back, and the completion pays the
shop and the rider in full. The carrier of a waybill (`liability:carrier:{id}`) is owed the long haul in the same way when the waybill
ends early after the package had reached the other city's hub.

**Chargeback before completion**: Dr `liability:customer_funds` / Cr `cash:<provider>`, like any refund. When the order arrives all the same, its
completion takes the whole price from `liability:customer_funds`, so what the bank had taken of it is put back there by us, part by part as in
the table above (borne by Yummy Chops): Dr `expense:refunds`, `revenue:service_fee`, `liability:vat` / Cr `liability:customer_funds`.

**Provider's fee**: Dr `expense:provider_fees` / Cr `cash:<provider>`.
**Payout**: Dr `liability:restaurant:{id}`, `liability:rider:{id}` or `liability:carrier:{id}` / Cr `cash:bank`.

Settlement refuses any order without a succeeded payment record.

### Interstate waybill (phase 3, [ADR-0015](../adr/0015-interstate-waybill.md))

| Event | Debit | Credit |
|---|---|---|
| Waybill paid | as for any order | `liability:customer_funds` |
| A waybill rider job (pickup or door delivery) completed | `expense:waybill_riders` | `liability:rider:{rider}` |
| Waybill completed: total `T`, VAT `X` | `liability:customer_funds` T | `liability:vat` X, `revenue:waybill` T − X |
| ↳ in the same transaction: carrier cost `L` (lane share of the line haul, fixed at quote time) | `expense:linehaul` L | `liability:carrier:{carrier}` L |
| Carrier paid by bank transfer (finance, bank reference, at most the balance owed) | `liability:carrier:{carrier}` | `cash:bank` |

All waybill postings are recorded against the waybill's order id. Rider jobs are internal orders with
`payment.provider = "internal"`: they hold no customer money and are never sent to a gateway. A customer
cancellation before the package reaches a rider or a hub is refunded in full like any paid order.

### Yummy Chops Plus, rewards and split bills (phase 4, [ADR-0016](../adr/0016-plus-rewards-group-orders.md))

| Event | Debit | Credit |
|---|---|---|
| Plus paid (`payment_records.purpose = plus`, verified) | `cash:<provider>` (price) | `revenue:plus` (price − VAT), `liability:vat` |
| A member's share of a group order (`purpose = group_share`) | `cash:<provider>` | `liability:customer_funds` |
| Paid group order completed | as for any order (the shares add up to the total) | |
| Reward voucher used on an order | `expense:promotions` (platform-funded discount at completion) | |

Plus details:

- **Price and VAT.** The Plus price includes VAT; `pricing.vat_inclusive_split` takes the VAT part out.
- **Member benefits** are fees that are not charged (free delivery, cheaper service fee), so a member's order
  books less `revenue:delivery` / `revenue:service_fee`, or more `expense:delivery_subsidy`. Riders are paid in
  full.
- **Refunds.** There is no automatic refund of Plus fees.

Points and vouchers:

- **Points are not money.** They are kept in Firestore (`loyalty_accounts`). The Command Centre reports the
  outstanding value, the discounts customers can still claim.
- **Vouchers.** Redeemed points, referral gifts and referral thank-yous become personal vouchers, priced like any
  platform voucher.

Split bills:

- **Payments.** A split-bill order has one succeeded payment per share (several per order). The order moves to
  `paid` (payment provider `group`) when they cover the total.
- **Unpaid expiry.** If the payment window ends first, the order is cancelled and every share is refunded in full.
  A late or duplicate share payment is refunded automatically.
- **Refunds after payment** are split across the share payments in proportion to what each person still has paid
  in. Each part goes back the way its payer paid, and the order changes status with the last part.

### Gateway failover

Checkout without an explicit provider tries the default gateway, then `PAYMENT_FAILOVER_PROVIDER` (if configured)
when the first cannot start the checkout; the response carries `failover_from`. After three consecutive failures a
gateway is tried last for two minutes. A second successful payment for the same order is refunded automatically.

## Refund & payout approval

- Customers and the Payment/Support agents can only **request** a refund review.
- Refunds above the configured auto-approve threshold, and all payouts, require approval by a
  `finance_manager` or `super_admin`. Approval actions are audited.
