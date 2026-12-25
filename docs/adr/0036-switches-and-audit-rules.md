# ADR-0036: Switches for what waits on a licence, and the rules settled by the platform audit

- **Status:** Accepted; the owner can change any of the rules below. The switches for wallet top-ups and pay on delivery
  went with [ADR-0038](0038-everything-paid-in-the-app.md); the one for pharmacies stays
- **Date:** 2026-12-25
- **Relates to:** ADR-0013 (wallet and cash), ADR-0018 and ADR-0025 (pharmacies), ADR-0027 (riders), ADR-0031 (trips)

## Context

The Command Centre showed three "feature flags" that nothing read: switching them changed nothing. At the same time two
parts of Yummy Chops may have to wait on launch day, because the law may ask for something first:

- **Pharmacies.** The Electronic Pharmacy Regulations 2026 ask a marketplace that connects customers with pharmacies for
  its own yearly licence from the Pharmacy Council of Nigeria.
- **Money kept in the wallet.** Whether a wallet that works on one platform only needs a licence from the Central Bank is
  a question for a lawyer.

The audit of 24–25 December also met situations no earlier decision covered.

## Decision

**1. A fixed list of switches, each of which works** (`services/api/src/gudmeal_api/services/switches.py`; Command Centre
→ Config → "Open or closed"). Unknown names are refused.

| Switch | On a real server (staging, production) | While it is closed |
|---|---|---|
| Pay on delivery | Open | Checkout does not offer cash |
| Wallet top-ups | **Closed until the team opens it** | Nobody can add money; refunds already in a wallet can still be spent |
| Pharmacies | **Closed until the team opens it** | Pharmacies are not listed, found or sold from; their page says "coming soon"; a pharmacy can set up its products but not open for orders |

This computer, the tests and the online test server sell nothing real, so everything starts open there.

**2. Rules.** `docs/API.md` ("Rules since the platform audit") describes them for developers. In short:

- *Orders.* A scheduled order is paid online and reaches the shop in time to prepare it. Allergies warn at checkout and
  never block; the meal planner always respects them. Nobody delivers their own order.
- *Refunds.* An order stays "refund pending" until the provider has paid; finance can settle one the provider never
  answered, from what its dashboard shows.
- *Riders.* The cash limit counts cash still to be collected. Withdrawals go to a saved bank account. An emergency shows
  on every page of the Command Centre until someone deals with it. A rider's position is shared until the delivery in
  hand is done.
- *Shops.* A statement covers whole days that are over. Who runs a shop follows the roles.
- *Accounts.* Riders and shops ask customer care to close their account, because it holds records of money.

## Consequences

- Adding a switch means adding the code that obeys it, in the same change.
- Before opening Pharmacies or Wallet top-ups on production, the owner needs the licence or the lawyer's answer; the
  switch's text in the Command Centre says so.
