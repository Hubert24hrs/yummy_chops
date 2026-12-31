# Order Lifecycle & State Machine

The state machine lives in `services/api/src/gudmeal_api/domain/order_state.py` and is the
**only** code path allowed to change `orders/{id}.status`. Firestore security rules deny every
client write to `orders`, and the AI service can only *request* actions through API tools.

## States

`draft`, `pending_payment`, `paid`, `submitted_to_restaurant`, `restaurant_accepted`, `preparing`,
`ready_for_pickup`, `rider_assigned`, `picked_up`, `in_transit`, `delivered`, `completed`,
`cancelled`, `refund_pending`, `partially_refunded`, `refunded`, `disputed`.

Terminal: `cancelled`, `refunded`.

```mermaid
stateDiagram-v2
  [*] --> draft
  draft --> pending_payment: checkout (customer)
  draft --> cancelled
  pending_payment --> paid: verified payment (system only)
  pending_payment --> cancelled: customer / payment timeout
  paid --> submitted_to_restaurant: system
  paid --> in_transit: waybill received at the origin hub (staff)
  draft --> ready_for_pickup: waybill rider job created (system)
  paid --> refund_pending
  submitted_to_restaurant --> restaurant_accepted: restaurant
  submitted_to_restaurant --> refund_pending: rejected / timeout / customer cancel
  restaurant_accepted --> refund_pending: shop cannot fulfil it / customer, while they may / the only thing is sold out
  preparing --> refund_pending: shop cannot fulfil it / customer, while they may / the only thing is sold out
  ready_for_pickup --> refund_pending: shop cannot fulfil it / customer, when no rider is found
  rider_assigned --> refund_pending: shop cannot fulfil it / something is sold out and the customer cancels, or it was the only thing
  restaurant_accepted --> preparing
  restaurant_accepted --> ready_for_pickup
  restaurant_accepted --> rider_assigned: dispatch
  preparing --> ready_for_pickup
  preparing --> rider_assigned: dispatch
  ready_for_pickup --> rider_assigned: dispatch
  ready_for_pickup --> completed: pickup order handed over (code)
  rider_assigned --> picked_up: rider
  rider_assigned --> preparing: rider unassigned (food not ready)
  rider_assigned --> ready_for_pickup: rider unassigned (food ready)
  picked_up --> in_transit
  picked_up --> delivered: OTP
  in_transit --> delivered: OTP
  delivered --> completed: system
  delivered --> disputed
  completed --> disputed
  completed --> refund_pending: support/admin partial refund
  disputed --> completed: resolved, no refund
  disputed --> refund_pending
  refund_pending --> refunded
  refund_pending --> partially_refunded
  refund_pending --> completed: refused, after it had arrived
  refund_pending --> disputed: refused, and it never arrived (the team looks at it again)
  partially_refunded --> disputed
  partially_refunded --> refund_pending
  cancelled --> [*]
  refunded --> [*]
```

Several states also allow `→ refund_pending` by an operations admin (manual intervention).
The exhaustive table — including which actor may perform each transition and its guards — is the
`TRANSITIONS` table in code and is covered by `tests/unit/test_order_state.py`.

## Actors

| Actor | Source | Notes |
|---|---|---|
| `customer` | Firebase user who owns the order | checkout, cancel before acceptance, dispute |
| `restaurant` | staff with a role on the order's restaurant | accept / reject, also later until a rider has it / more time / preparing / ready / pickup hand-over |
| `rider` | the rider currently assigned to the order | arrived / pickup / in transit / deliver (OTP) / hand back before pickup |
| `system` | API internals (payment verifier, dispatch, timers) | never reachable from a client request body |
| `support` / `operations` / `super_admin` | staff roles | manual intervention — always audited, reason required |

## Guards

- **→ paid** only from the payment service after server-side verification of amount, currency and reference.
- **Nothing reaches a shop unpaid**: there is no step from `pending_payment` to `submitted_to_restaurant`
  ([ADR-0038](../adr/0038-everything-paid-in-the-app.md)).
- **Money guard** (`_money_guard`): an order holding customer money can only be refunded (`refund_pending`),
  never just cancelled. A waybill's rider jobs hold none, so they are cancelled.
- **→ delivered** requires the customer's 4-digit delivery code; 5 failed attempts lock the code. The team can do it only
  with that code or by saying how they know (they called the customer, a message, a photo); that stays in the history.
- **→ picked_up** requires that the shop pressed Ready (`riders.pickup_needs_ready`), and its code when the team has
  switched that on (`riders.pickup_code`). Packages and waybill jobs have no shop, so neither counts for them.
- **Customer cancels** free of charge until the shop accepts, for as long as `cancellations.free_minutes_after_accept` says
  after that (0 at first), and again when no rider was found for `delivery.no_rider_choice_minutes`.
- **Something is sold out** ([ADR-0046](../adr/0046-sold-out-after-the-order.md)): while the customer has not decided what happens, the order can
  be neither ready nor collected. Only with such an open question may the system end an order the shop works on, or the
  customer one that has a rider.
- What an order allows right now is computed in `domain/order_rules.py` and sent as `actions` (`moves` for the team).
- **ready_for_pickup → completed** requires `fulfillment == "pickup"` and the pickup code.
- **Waybills** (`vertical = "waybill"`, [ADR-0015](../adr/0015-interstate-waybill.md)):
  - `paid → in_transit` happens when the origin hub scans the package in.
  - `in_transit → delivered` is done by the system when the last-mile rider delivers with the recipient's
    code, or by hub staff at collection with the recipient's collection code.
  - The detail (at the hub, departed, arrived, ready for collection, out for delivery) is `waybill.stage`
    plus milestones, changed by compare-and-set with each transition.
  - `_flow_guard` keeps these edges for waybills only.
- **Waybill rider jobs** (`leg_of` set):
  - They go `draft → ready_for_pickup` (system) without payment.
  - First-mile jobs are completed by the hub's scan, never by the rider.
  - Customers cannot check them out, cancel them or dispute them; the system can call them off before
    pickup.
- **Packages and waybills** never go to `submitted_to_restaurant`: they have no shop.
- **Group orders** (`group_order_id` set, [ADR-0016](../adr/0016-plus-rewards-group-orders.md)):
  - The host places one ordinary order.
  - In split-bill mode it waits in `pending_payment` until every member's share is paid, then moves to
    `paid` (payment provider `group`) and on to the store as usual.
  - If the unpaid-order expiry or the host cancels it first, it goes `pending_payment → cancelled` and
    every paid share is refunded.
  - Split-bill orders refuse direct checkout.
- **The same step again** by the same person, with nobody else's step in between, is not refused: they get the order as it is. Their
  first answer may have been lost on the way.
- **rider transitions** require `order.rider_id == actor.uid`.
- **restaurant transitions** require the actor to hold a restaurant role for `order.restaurant_id`.
- Every transition is a compare-and-set on the current status (Firestore transaction) and appends an
  `order_events` record with actor, reason and timestamps.
- **Several people at one order in the same second** (the shop, the rider, our team): Firestore lets one go first. The others start
  anew with what the order says then, each after a short pause of a length of its own, for up to ten seconds
  (`repositories/firestore_store.py`), so nobody is refused only because of the crowd and nobody's change is lost.

## Readiness vs. assignment

A rider is called so that they arrive as the food is ready: 15 minutes before the time the shop gave
(`riders.call_lead_minutes`), or at once when it is ready earlier ([ADR-0040](../adr/0040-reliable-orders.md)). When the
rider accepts, the order moves to
`rider_assigned` even if the kitchen has not finished; the kitchen's "mark ready" action then only records
`ready_at`. If a rider is unassigned, the system restores `preparing` or `ready_for_pickup` based on `ready_at`.
