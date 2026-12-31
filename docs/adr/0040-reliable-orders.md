# ADR-0040: Reliable orders: a promise with a time, riders called in time, and nothing left waiting

- **Status:** Accepted
- **Date:** 2026-12-25
- **Context owner:** the owner's upgrade brief of 2026-12-25: remove what people complain about at other delivery
  platforms (late orders without a word, no rider, orders cancelled without a reason, support that knows nothing)
- **Relates to:** ADR-0004 (state machine), ADR-0010 (tasks), ADR-0031 (rider trips), ADR-0037 (notifications)

## Context

An order had a status but no memory of what was promised. The time shown at checkout never moved, riders were called the
moment a shop accepted, and when a step did not happen (no answer, no rider, a silent phone) somebody had to notice it by
looking. Staff could set any allowed status by hand, also "delivered", without saying how they knew.

## Decision

**1. One expected time, kept up to date.** `services/arrivals.py` is the only code that writes
`estimated_delivery_at`; the rules are in `domain/times.py`. It moves when the shop accepts, needs more time or is ready,
when a rider takes or drops the order, and with every position. When a shop is past its own time, or the phone of the rider is silent, it
moves on by itself, so nobody reads a time that is over. `promised_delivery_at` is what was promised first and never changes, so "late" means later than promised. The customer hears of a new time when it is 10 minutes or more later than
they were last told, and in every message that is sent anyway. One message per event, not two.

**2. Riders are called so that they arrive as the food is ready:** 15 minutes before the time the shop gave, or at once
when it is ready earlier. For several shops with one rider: for the last one, but the first one does not get cold. For a package that is
booked for later a rider is called half an hour before; the offer and the job say the time, and that is when they have to be there.

**3. A job belongs to one rider.** Taking, changing, handing back and taking away change the order, the rider's list and the
assignment in one transaction. Offers are numbered per job (`{order or trip}-{n}`), so two searches in the same second make
one offer. A finished delivery counts once.

**3a. Who is asked** (`domain/dispatch.py`). One who never got to answer is asked again; one who said no, or had the job and gave it
back, is not, and neither for the rest of that trip (one closed shop does not count). A rider with an order in hand gets another only
when both go together: nothing collected yet, the shops at most 1 km and the doors at most 2 km apart. That also holds for a shop of
their trip that accepts later. One question at a time, and one that we take back does not count for the rider.

**4. The shop says when it is ready.** A rider can collect an order only after the shop pressed Ready. The shop can ask for
more time (60 minutes at most, the customer and the rider hear it) and can still say that it cannot fulfil an order until
the rider has it: the customer gets everything back, and what is sold out is switched off on the menu in the same step. The
team can also have shops ask riders for a code (off at first).

**5. Lost connections do no harm.** A rider who sends a step again gets the order as it is. A step tapped without a
connection keeps its time (up to 30 minutes back, never before the step before it). A rider who says they have an order that
is somebody else's now is told to stay where they are, and the team is told. The same when "collected" or "delivered" reaches us after
our team stopped the order: it stays stopped, and the rider is told to keep what they have. Both wait for our call, so these alerts stay
until our team closes them.
A tap from before a rider had the job does not count. A shop, or
somebody of our team, whose answer got lost and who taps again gets the order as it is, as long as nobody else has done anything since.

**6. The order watch** (`domain/watch.py`, `services/watch.py`) looks at every active order each five minutes and at the exact
times that matter. What is wrong becomes an alert for the team, a ticket of the category `operations`: no answer from the
shop, not ready in time, no rider, a rider who does not come or is silent, a late delivery, an order that nobody collects, a waybill
past its day, a rider's report, a shop that turns down or delays many orders, a rider who gives many jobs back, a refund or payment that
needs a person. So do the steps that the server takes by itself, when it has tried them again and again: a paid order that does not get to
its shop or to the riders (10 minutes), a delivered one that is not finished (15), a refund that is not on record, and money for an order
that was called off (an hour). An alert ends by itself when its reason is gone, and gets more urgent when nobody looks at it (10 and 20 minutes). It
always names the rider who has the order now. What riders wrote before stays in its notes. One that somebody took is silent, and one
that somebody has solved stays solved, but not for ever: when its reason is still there without another word from our team, it is open
again and at least `high`, after 30 minutes where people wait by the minute, 4 hours for an order under review or for requests, a day for
the rest (`again_after`). A note counts as a word. Something new brings it back at once: the next order of the same trip, or a waybill
that has not moved for a day at the next place. What a rider says about a shop is over once they have the order. A shop that does not answer is `high` from the start: half of its minutes are gone,
and after the others the order is refunded. The watch also helps by itself:

- no answer in time: the order is called off and refunded, with the reason (as before);
- no rider for 10 minutes: the customer hears that we keep looking; after 30 they may cancel and get everything back;
- a rider who took a job and does not come closer is asked, and 10 minutes later another one is called. Only when fresh
  positions show it; when we do not know where they are, a person decides. The clock starts when the food was ready, not before, and a
  rider who stands at a shop of their trip, or around the corner, is left alone. So is one who brings, or waits for, another delivery that
  we gave them: the alert is there, and a person decides.

**7. What an order allows is decided once,** in `domain/order_rules.py`, and sent as `actions`. Websites and apps show buttons
from it instead of repeating the rules. Words for customers and shops are in `domain/wording.py`; the staff's own notes no
longer reach a customer.

**8. The team acts with a reason and leaves a trace.** Only steps that make sense are offered (`moves`). "Delivered" needs the
customer's code, or how the team knows it. A rider who does not fit can be assigned only with a second yes, one who is not
verified or is suspended never. Everything is in the audit log. Suspending a rider gives back what they have not collected; the watch
finishes that when it stopped half-way. Only the team ends a suspension, and that is no check of the ID card: whoever
waited for the check before waits for it again (`suspended_from` says what they were).

**9. The limits are settings,** not code: `GET`/`PUT /v1/admin/config/operations` (minutes, percentages, switches), versioned and
audited like prices.

## Consequences

- Shops have to press Ready. Until they do, the rider's app says so, and the team can switch the rule off
  (`riders.pickup_needs_ready`).
- Alerts are support tickets, so there is no new collection. Lists of customers' requests leave them out.
- Firestore needs three new indexes (`firebase/firestore.indexes.json`), deployed before the server.
- Apps from before keep working: every new field in a request is optional, and answers only gained fields. The customer's
  answer lost `cancellation_reason` (the staff's words); no app showed it.
- A step that was lost between two systems (an answer timer, a delivery that was not completed, a notice that was never sent)
  is found by the sweep within minutes.
