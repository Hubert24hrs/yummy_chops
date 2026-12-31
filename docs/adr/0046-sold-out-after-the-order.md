# ADR-0046: Something is sold out after the order: the customer decides, and gets back what they don't get

- **Status:** Accepted
- **Date:** 2026-12-25
- **Context owner:** the owner's upgrade brief of 2026-12-25: "Require explicit customer approval before substitution", and a refund for
  what is not delivered
- **Relates to:** ADR-0005 (prices only from the server), ADR-0007 (ledger), ADR-0016 (group orders), ADR-0018 (named this as not built),
  ADR-0040 (reliable orders), ADR-0041 (refund rules), ADR-0043 (counting what is left)

## Context

A menu can be wrong for ten minutes. Until now a shop that found one thing missing had two ways: call off the whole order, or send
something else and hope. The first lets the customer down for a drink; the second is the complaint people make most about food apps.

## Decision

**1. The shop says what is missing, and may offer something else.** From the moment it takes the order until it is ready, for some or all
of a line. An offer comes from its own menu, with its options, and must be there in the number that is needed. The customer reads the offer
next to what it changes, and a warning when it contains something they are allergic to. What they wrote about allergies at checkout is
kept in the note of one line; when that line comes off the order, another line of theirs takes it over, so the kitchen still reads it.

**2. Nothing is replaced without a yes.** The customer has a few minutes (`changes.answer_minutes`, 8 by default) to take what is offered,
have the thing left out, or cancel the order. Silence means *left out and refunded*, never *replaced*. At checkout they can say it
beforehand: ask me, leave it out, or cancel the order; the choice is remembered for the next time.

**3. While the question is open nothing leaves the shop.** The order can't be marked ready or collected, neither by the shop nor by our team
or the rider. The rider sees why it takes longer.

**4. It never gets dearer.** An offer that costs more is refused, unless the shop gives the difference: then the customer pays the old price
and the shop earns the old amount. A cheaper offer gives the difference back.

**5. The order is what it is now.** Its lines, its price and what everybody earns from it are worked out again from the numbers it was
ordered with (never from today's prices): service fee, VAT and a discount shrink with the food; delivery stays, because the rider still comes.
Everything that looks at an order later (the receipt, points, the shop's earnings, refunds, commission) needs no exception. What was
taken off stays on the order in a list of its own (`changes`), with who said what and when.

**6. What it costs less goes back at once,** as a refund of its own (`item_removed`), to whoever paid for it: in a group order where
everybody paid their share, to the friend whose it was. Nobody has to approve it: the amount comes from the change of the price, not from a
person. It is booked against the money we hold for the customer, also when it is only made after the delivery, so no earnings are touched twice.
Later refunds of the same order start from the smaller order.

**7. The last thing can't be left out:** without it there is no order. When that is what the answer comes to, the order is called off and
everything goes back, also with a rider on the way, who hears it and is free again.

**8. Nothing hangs.** One field, `change_due_at`, says when something has to happen next: the time to answer is over, or a refund has to be
made. A timer and an event normally do both; the order watch does it when one of them got lost. An answer and the end of the time at the
same moment: one of them counts.

**9. It counts for the shop.** Something sold out after the order shows in the shop's figures (`sold_out`), and an order that ended for this
reason counts as called off by the shop, whoever pressed the button. Something the shop found after all does not count. The customer is
not marked as somebody who cancels.

## Consequences

- The shop can take the thing off the menu in the same step, and should: the next customer would run into the same. When it was there
  after all, the menu has it again, unless somebody has changed it there since.
- The host decides for the whole group, as the order is theirs; the friend whose it was is told.
- Packages and waybills have nothing that can be sold out. Prescription items are never offered as a replacement.
- What was not there does not go back into the shop's count when the order is called off later.
- A refund takes as long as the customer's bank takes, up to 10 working days. We say so, and don't promise more.
- Weighing and changing the price upwards ("the fish was 1.2 kg") stays out, as in ADR-0018: a customer never pays more than they agreed to.
