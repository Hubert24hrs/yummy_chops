# ADR-0038: Everything is paid in the app: no wallet, no pay on delivery, no cash

- **Status:** Accepted (replaces ADR-0013, and the wallet and cash parts of ADR-0015, 0016, 0019, 0028, 0030 and 0036)
- **Date:** 2026-12-25
- **Context owner:** the owner, 2026-12-25: "remove yummy chops wallet and payment on delivery, all payment should be
  made on the app, also remove the yummy chops wallet"

## Context

Checkout offered three ways to pay: the payment page (card, bank transfer or USSD), the Yummy Chops wallet, and cash to
the rider. The last two cost more than they gave:

- The wallet held customers' money, which needs a lawyer's word on the Central Bank's rules before real money goes in.
  It was closed on a real server until then (ADR-0036).
- Cash meant orders cooked for people who may not pay at the door, riders carrying other people's money, a limit on it
  for each rider, and a Cash page to follow who still owed what.
- Every rule about money existed three times, once for each way to pay.

## Decision

1. **One way to pay.** Food, groceries, medicines, foodstuff, beauty products, packages, waybills, shares of a group
   order and Yummy Chops Plus are paid on the payment provider's page: card, bank transfer or USSD. Nothing reaches a
   shop or a rider before the provider has confirmed the payment. The state machine has no step from an unpaid order to
   a shop any more.
2. **No wallet.** No balance, top-up, refund into a wallet or automatic renewal of Plus. Plus is paid for 30 days at a
   time; members are reminded once, three days before it ends, and renew it by paying again.
3. **Refunds go back the way the customer paid**, through the provider. When Paystack cannot send one because it does
   not know the customer's bank account (some transfers), the refund is shown to finance as "needs bank details". It is
   not a failed refund: Paystack still holds it, so it is not sent a second time.
4. **Riders carry no money.** They deliver with the customer's code and nothing else. Collecting money from a sender's
   buyer (cash on delivery for packages and waybills, ADR-0013, ADR-0015) is gone too: the buyer pays the sender
   directly.
5. **Removed, not switched off.** The routes, screens, settings, switches, ledger postings and tests are gone. An app
   from before gets an answer it can show: "Orders are paid by card, bank transfer or USSD now. Please update the app."
6. **History stays.** The ledger is append-only, so old wallet and cash entries, their accounts and tables remain and
   can be read. No migration deletes anything. A payment from before that is confirmed late (somebody still had a top-up
   page open) is flagged for finance.
7. **What a carrier is owed** for the long haul of waybills was on the Cash page. It has its own page now
   (`GET /v1/admin/carriers/balances`).

## Consequences

- People without a card or a bank app cannot order. Bank transfer and USSD on the payment page are there for them.
- A refund takes as long as the bank takes (up to 10 working days), where a wallet refund was immediate.
- Paying takes a moment longer than one tap on a balance. A saved card at the provider would bring that back (later).
- Migration 0007 lets a refund be marked `needs_attention`. It runs before the new server starts; the old server works
  with it as well.
- The server, Yummy and the websites go online together, then the apps. The apps from before go on working for
  everything but the wallet and cash. Their page for Yummy Chops Plus starts on the wallet: a customer has to tap "Card,
  bank transfer or USSD" there first, or update the app.
