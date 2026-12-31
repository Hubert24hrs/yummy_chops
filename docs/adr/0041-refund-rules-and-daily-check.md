# ADR-0041: Refunds by rule, told step by step, and books that are checked every day

- **Status:** Accepted
- **Date:** 2026-12-25
- **Context owner:** the owner's upgrade brief of 2026-12-25: money back without a fight, no refund that is called done and
  is not, no payment that gets lost, and books that somebody checks
- **Relates to:** ADR-0006 (payments), ADR-0036 (switches and audit rules), ADR-0038 (everything paid in the app),
  ADR-0040 (reliable orders)

## Context

A refund was one amount with a sentence. Who bore it, and which part of the price it was, was up to the person who typed it. The
customer read "refunded" on the order or heard nothing. A refund that the provider could not finish waited until somebody
looked. Nobody compared our books with the provider's.

## Decision

**1. The reason decides** (`domain/refunds.py`). Every refund has a `reason_code`. For each reason the owner's rules say how much
of the food, the delivery and the fees goes back, who bears it (Yummy Chops or the shop), and whether a person has to agree. The
rules are part of the prices document (`/v1/admin/config/pricing`, `refunds.rules`), versioned and audited like the prices.

| Reason | Food | Delivery | Fees | Borne by | Without asking anybody | Paid all the same |
|---|---|---|---|---|---|---|
| Customer cancelled · shop turned it down, did not answer or cannot fulfil it | 100 % | 100 % | 100 % | Yummy Chops | yes | |
| No rider was found | 100 % | 100 % | 100 % | Yummy Chops | yes | the shop, when the food was ready |
| Called off after it was prepared | 100 % | 100 % | 100 % | Yummy Chops | no | the shop, and the rider who came |
| Not delivered | 100 % | 100 % | 100 % | Yummy Chops | no | the shop |
| Paid twice, paid too late, wrong amount | 100 % | 100 % | 100 % | Yummy Chops | yes | |
| Missing, wrong or bad item | 100 % of the items | | | the shop | no | |
| Damaged on the way | 100 % of the items | | | Yummy Chops | no | |
| Late | | 100 % | | Yummy Chops | no | |
| Chargeback by the bank | all of it | | | Yummy Chops | the bank decided | |

The last column also holds for the rider jobs of a waybill: called off while the rider stood at the door, the job is paid.

An order that never arrives always gives everything back: the server refuses rules that say less. VAT goes back with the delivery
and the fees that it was charged on. A discount lowers every item by its share. No refund is ever more than what earlier ones
left, part by part and item by item. The voucher of an order that is called off before it was completed can be used again at once: it
does not wait for the money, which can take days, unless finance has to agree to the refund first.

**2. The team gets a proposal, not an empty box.** `GET /v1/admin/orders/{id}/refund-proposal` says what the rules give for a
reason and for the items that are ticked. Another amount is possible, up to what is left; then finance decides, never the
person who asked (403 `own_request`). Only when nobody else on the team may do it do they decide alone, and the audit log says that
it was their own request. What has waited for that decision for a day becomes an alert (`refund_waiting`), like a refund that failed.

**3. A refund is done when the provider says so.** The customer reads and hears each step: being checked, on its way (how much and
where to), needs your bank details, paid back, not approved. Nobody can mark one as made: the provider is asked first and its answer
counts. "Not made" is possible only when the provider knows nothing of it an hour after it was sent. A refund the provider
holds for bank details goes on with those details; it is never sent a second time as a new one. A refund that failed can be tried
again: that is a new attempt with a new number, the numbers of the attempts before stay on record, and before money goes out again the
provider is asked about every one of them. While it cannot be asked, nothing is sent. A number that somebody types in counts only
when the provider says that it is a refund of the same payment and the same amount.

**3a. A message is a reason to ask.** The provider's messages about refunds name the payment and the amount, not the refund. So the
refund is looked up first, by its number or on the provider's list. A message is believed by itself only when nothing else on our books
explains it: another refund of the same amount, an attempt before, or a bank that is taking the payment back. What cannot be told apart
waits for the hourly question.

**4. Bank details are asked for only when the provider needs them.** The customer (or finance, for them) gives a bank and an account
number, sees the name the bank has for it, and says yes. We keep the bank's name and the last four digits.

**5. A payment that does not fit is not lost.** An amount or a currency we did not ask for is flagged. Finance takes it as paid
when it is exactly right, or gives back what arrived. A payment for an order that was called off, a second payment for the same order
and a bank's chargeback are found and settled by the same rules. Before paying, the shop must still be open and every item still
be sold (409 `no_longer_available`). After a payment that did not fit went back, the customer can pay again.

**5a. What a bank takes back is ours to bear.** A chargeback is booked against what is really left of the payment. It counts first for what
we owed the customer apart from the order (a second payment, a payment that came too late, something that was sold out), and only
then for the price of the order. A refund that still waited and no longer fits is called off (`called_off`), and when the bank took only a
part, the rest that is still owed becomes a refund of its own: nobody is paid twice, and nobody gets less. When one payment was for
several shops, the bank's part counts first for the orders that still have their money, then for money that is on its way back, and last
for what had gone back before, so what the other orders are owed still fits. What went back twice all the same is our loss, and the team
is told. An order that is on its way goes on: the shop and the rider are paid for it.

**5b. An order goes on when the last part of its refund has ended.** A group's order, a mixed cart and an order that was paid twice have
several refunds. The order waits for all of them, however each one ends, and then moves once: `refunded` when everything went back,
`disputed` when it never arrived and a part was refused (the team looks at it again), otherwise `partially_refunded`, or `completed`
when nothing went back.
Two refunds of one payment can be written in the same moment (a friend's share was paid twice, and the host calls the order off): each
takes what is left of the payment, and the sweep asks back whatever nobody has asked back yet.
An order that was paid twice keeps the payment it heard of first. Until it has heard of one, none goes back.

**6. Each part of a refund is booked where its money was** (see [payments-and-ledger](../architecture/payments-and-ledger.md)). When the
shop bears a refund, our commission on it goes back too, and so does a voucher that we paid for. What a shop or a rider is paid
although the order came to nothing is `expense:compensation`. They are paid like that once for an order, however often its refund is asked
for; when the order arrives after all and is settled, it goes back, because the settlement pays them in full. The same holds for the
carrier of a waybill that ends early once the package has reached the other city.

**7. The daily check** (`services/money_checks.py`, every night) compares yesterday with the provider's own lists of payments and
refunds, both ways: what the provider has and we don't, and what we have and the provider doesn't. It puts right what the provider
settled without us hearing of it, books what the provider kept (`expense:provider_fees`), and checks that debits equal credits.
Anything else is written down and becomes an alert (`books_differ`), which ends when the day is checked again and is in order. A day
whose check could not be finished, or never ran, is checked on the nights after it, for a week. A payment that went back since
(Paystack calls it `reversed`) is still a payment, and before one is reported missing the provider is asked about it by name. The
check is started from outside: when none ran for 36 hours, the sweep tells finance.

Four more things open that alert, because nothing else would tell. A finished order that the books still refuse after an hour: its shop and
its rider see nothing of their money. A provider that does not answer when we ask how payments went: orders are paid and do not go on. A
provider that took three or more payments on a day and told us of none by itself: payments go on, since we ask as well, but nobody would
hear of a dispute. And a dispute about a payment that is not on our books, as an alert of its own (`chargeback`): the bank wants its answer
in time all the same. Each ends when its reason is gone.

**7a. Asking the provider about refunds never keeps an order waiting.** The sweep does it last. It asks about each refund at most once
an hour, those not asked for the longest time first, and a round ends after 20 seconds: a provider that does not answer costs one
round, not the riders and late orders that the same sweep looks after.

**7b. What somebody does on the provider's own pages gets on our books too.** A refund made there is found (its webhook, or the daily
check) and an alert says so. Somebody asks for the same refund here, and whoever approves it gives its number at the provider: the
provider has to confirm it, and nothing is sent. When a part was given back there, the provider refuses a refund of all of it: finance
names that part's number, it gets on the books, and the rest goes out. Two refunds of the same amount never share a number. When a page
of the provider brings money a second time, the team is told; the second payment is no payment of an order and goes back by hand. A
payment that did not fit and was given back there is closed with "Give it back" on the Payments page: the provider says that it went
back, and nothing is sent.

**7c. The money for Yummy Chops Plus goes back from the payment.** No order's page can do it. Our team asks for it at the payment
(`POST /v1/admin/payments/{id}/refund`, all that is left or a part), and it waits for finance like every refund, also with the number of
one that was made on the provider's own pages. A period whose money is with the member again ends (from us, or because their bank took
it); one that comes after it starts earlier. For a part of the money they keep it.

**8. A report for the accountant** (`/v1/admin/reports/money`): income, costs, VAT, what is owed, for any period, and every line of
the books as a CSV file.

## Consequences

- Migration 0008 (columns on `refund_records` and `payment_records`, the table `check_runs`). Refunds from before have no parts and are
  booked as they were.
- A new Cloud Scheduler job, `daily-check` (`infra/scripts/jobs.sh`), which may take five minutes.
- Flutterwave gives no lists here, so days with payments through it are not compared. Paystack's are. Such a day is marked
  "not compared" with the sum, and finance looks it up on Flutterwave's pages; the fees it takes are not booked. Every message of
  Flutterwave that is not about a finished payment is an alert, because it can be a bank that waits for an answer.
- Money still takes as long as the bank takes: up to 10 working days for a card. No rule changes that.
