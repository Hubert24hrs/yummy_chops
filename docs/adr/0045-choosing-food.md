# ADR-0045: Choosing food: words that find it, filters, dishes for each customer, and addresses a rider finds

- **Status:** Accepted
- **Date:** 2026-12-25
- **Context owner:** the owner's upgrade brief of 2026-12-25
- **Relates to:** ADR-0012 (one pipeline), ADR-0033 (city-wide delivery), ADR-0043 (pauses and stock)

## Context

Search kept a fixed number of words for each item, in the order they came: a long description pushed the name out, and the dish could not
be found by its own name. Somebody in Enugu found dishes from Lagos. There were no filters. "Order again" put a new price on an old order,
but did not say what the shop no longer had. Riders called customers to find a gate, a block or a floor.

## Decision

**1. The name first.** An item is found by the words of its name and how they begin, then by its description, kind, tags and the shop's kind of
food, at most 60 words. Accents and capitals do not matter; half a word finds something ("jolof"), a word with a small mistake too.
When the rule changes, a version number makes the nightly job work out all items again.

**2. Only what can be delivered there.** With a place, search and lists show shops of the same city.

**3. Filters that say what they mean:** stars (only shops that somebody rated), price level, distance, minutes, and an order by arrival time.
Distance and minutes count only when we know where it should go; without a place they hide nothing.

**4. "For you" (`GET /v1/me/for-you`)** is worked out from what is there, without an AI model and without telling anybody else: dishes from
their own finished orders, the most ordered first, then their favourite shops' best dishes, then the kinds of food they named. Each dish
says why it is there ("You ordered this 3 times"). Never shown: what is sold out, what a shop that has paused sells, and what the customer is
allergic to. Whoever switches personalisation off in their profile gets none.

**5. Ordering again says what is missing.** The new price names what the shop no longer sells. With `cart_only` it makes no price, and the
things go into the cart, where they can be changed.

**6. An address has room for what riders ask for:** estate, building (house, block, floor), and gate, next to the street and the note.
The customer can correct them until the order is delivered; the rider sees it at once.

## Consequences

- Until the nightly job has run once after this release, items keep the words they had.
- An allergy warning reads what the shop wrote. It cannot know what the shop did not write, so checkout still asks.
- A list by personal taste needs orders. A new customer sees the most loved dishes, as before.
