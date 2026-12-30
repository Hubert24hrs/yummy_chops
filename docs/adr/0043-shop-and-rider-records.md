# ADR-0043: How shops and riders are doing: figures, one score, and only what was theirs

- **Status:** Accepted
- **Date:** 2026-12-25
- **Context owner:** the owner's upgrade brief of 2026-12-25: shops that turn orders down, forget things or are late must be
  visible, and a good shop or rider must not pay for what others did
- **Relates to:** ADR-0036 (switches), ADR-0040 (reliable orders), ADR-0041 (who bears a refund), ADR-0042 (complaints)

## Context

The only figure was an acceptance rate, and it blamed shops for orders that customers had cancelled. Ratings did not move after the
first hundred or so, because they were averaged from rounded values. Nobody could see which orders a figure came from, or say
that one of them was not the shop's fault. A shop that was full could only close by hand, and stayed closed when nobody thought of it.

## Decision

**1. Figures from the shop's own orders** (`domain/reliability.py`): taken, turned down, not answered, called off after taking, late, and
wrong. "Late" means later than the shop said **first**, by more than `late_tolerance_minutes`. "Wrong" means a refund that the shop had
to bear and finance agreed to: a complaint alone counts for nothing. What a customer, a rider or our team called off never counts.

**2. One score, 0 to 100**, for our team. The parts and their weights are settings (`reliability` in the operations document):

| Part | What it is | Weight |
|---|---|---|
| accepting | orders taken ÷ (taken + turned down + not answered) | 30 |
| keeping | taken and not called off by the shop afterwards | 20 |
| on time | ready within the time it said first, with the tolerance | 20 |
| correct | completed without a refund the shop had to bear | 20 |
| rating | (stars − 1) ÷ 4 | 10 |

A part without data gives its weight to the others. With fewer than `min_orders` decisions there is no score. It is worked out every
night for the list, and at once on a shop's page, where every order that counted is listed with the reason. Our team can leave an
order out, with a reason (audited); then complaints about it count no more either, and the stars that the customer gave stay.

Customers give the shop and the delivery their stars apart, on the website and in the app, so that a shop does not pay for a slow
rider, nor a rider for cold food. For an order that is collected they rate only the shop, and for a package only the delivery.

**3. The score changes nothing by itself.** Only when the owner switches on `affects_listing` do shops below `low_score` come after other
shops that are as near. The shop sees its own figures, with the reasons and the latest reviews, but not the score.

**3a. Customers are told what a shop really needs.** The same nightly look writes on the shop how long it needed lately, from taking an
order until it was ready (`measured_prep_minutes`, the middle of its orders; nothing with fewer than `min_orders`). Lists, the shop's page,
the basket, Yummy and meal plans count on that time when it is longer than the one the shop says. When it is shorter the shop's word
stays: some press Ready at once. Once a shop has taken an order, the minutes it says there count.

**4. Closing for a while ends by itself.** "Not taking orders" for 15, 30, 60 or 120 minutes, and "sold out today" for a dish or for one
choice of it, are over when their time is over, wherever the shop is read. Customers read when the shop is back.

**5. Counting what there is, for shops that want to** (`services/stock.py`). An item can have a number (`stock_left`): typed in, or from the
column "number left" of the menu file. An order that reaches the shop takes its share, and at 0 the item is sold out by itself. Nobody can
order more than there is; from 10 down customers read "only 3 left". What is called off comes back, except food that was already cooked
and what the shop says is gone. If two people pay for the last one, the shop is told to check the second order. Items without a number work
as before. The number is for the whole menu, so shops with branches, which share one, should not count.

**6. News for shops in the browser.** The partner site can register a browser for notices (Firebase web messaging, ADR-0037): a new order,
a rider who waits, a complaint. It goes to everybody of the shop who allowed it. It needs a key from the Firebase console
(`NEXT_PUBLIC_FIREBASE_VAPID_KEY`); without it the site rings only while it is open.

**7. A rider's figures** (`domain/rider_record.py`): offers, taken, declined, missed, given back, delivered, on time, minutes to the
shop and waiting there, complaints, stars. An offer that ran out while the app was closed is not "missed", and a trip of several orders
that is given back at once is one job. **On time** is measured from what
was in the rider's hands: at the door by the promised time or, when the food was ready late or nobody was found for a while, as soon as they
could have been there from then on. The rider sees the same figures as our team. There is no score for riders, and no penalty.

**8. A photo at the door, if the rider wants one** (`services/proofs.py`): when a neighbour or the gateman took the order. It never takes the
place of the customer's code. The customer, the rider and our team can see it. It is deleted after 60 days, and with the customer's account.

## Consequences

- Shop and rider ratings keep the sum of all stars. The ones from before start from their rounded average.
- `daily-check` also works out the records and deletes old photos.
- The new collections `shop_records` and `rider_records` are only ever read by our team, through the server.
- A score says how a shop kept its word, not how good the food is. That is what the stars are for.
