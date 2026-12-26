# ADR-0044: Reaching people: the list of notices, what they choose, other ways than the app, and calls

- **Status:** Accepted. The list and the choices work everywhere. Text messages, e-mail, WhatsApp notices and masked calls are built and
  covered by tests against stand-ins; **none of them has been tried with a real account yet**, and all are off until somebody sets them up
- **Date:** 2026-12-25
- **Context owner:** the owner's upgrade brief of 2026-12-25: people must learn in time what happens to their order and their money
- **Relates to:** ADR-0017 (WhatsApp), ADR-0037 (notices on phones), ADR-0040 (reliable orders), ADR-0041 (refunds)

## Context

News reached a customer in one way: a notice in the app, on a phone that shows notices. Somebody who orders on the website, or whose
phone hides them, learned that the shop had called off their order when they looked. A notice that was swiped away was gone. And a rider
and a customer who call each other see each other's private number.

## Decision

**1. Nothing that was told is lost.** Every notice stays in the account's list, the newest first, with a dot for what was not opened yet
(`GET /v1/me/notifications`). An app shows only its own: a rider who also orders food does not find jobs among their orders, and an answer
of ours is where it was asked. Offers of a job are not in the list: they are over after some seconds, and a busy rider gets hundreds.
A notice that could not be saved is saved again. When a step was saved and the server stopped before its news, the news comes when somebody
presses again or with the sweep, and nobody is told twice.

**2. Few choices, and none that would hide what matters.** People can switch off notices about points and Plus on their phone, e-mail, and
text messages; WhatsApp they switch on. News about an order, money, or an answer from us always reaches the app. A choice is only
offered when that way is set up (`notices` in `GET /v1/config/public`).

**3. What goes out in which way** is decided with each piece of news, not by the person who wrote the code around it:

| News | App | E-mail | Text message | WhatsApp |
|---|---|---|---|---|
| Steps of an order, from "Payment received" on | ✓ | – | – | ✓ |
| Called off by the shop, by us, or because nobody answered | ✓ | ✓ | ✓ | ✓ |
| Something is sold out and they have to choose ([ADR-0046](0046-sold-out-after-the-order.md)), until the time to answer is over | ✓ | – | ✓ | ✓ |
| "You can cancel now": the search for a rider takes long | ✓ | – | ✓ | ✓ |
| The rider is outside | ✓ | – | ✓ | ✓ |
| Delivered (with the way to the receipt) | ✓ | ✓ | – | ✓ |
| A refund that needs bank details | ✓ | ✓ | ✓ | ✓ |
| Other steps of a refund | ✓ | ✓ | – | ✓ |
| "We have your request", and an answer from customer care (a shop gets them on the shops' website instead of the app) | ✓ | ✓ | – | ✓ |
| Points, Plus, jobs, a rider's account | ✓ | – | – | – |

A text message costs money and interrupts, so it only goes to people **without our app**, for news that cannot wait. While the rider is on
the way it goes to the number at the door: they may have ordered for somebody else.

**4. Only to an address that is theirs.** E-mail goes to a confirmed address only, WhatsApp only to a number that was connected to the
account in a chat, where the person agreed to it. No provider is told more than the text and where it goes.

**5. Never twice, never said to be sent when it was not.** Each way is a task of its own, so a slow provider holds up nothing. The
server writes down that it sends before it sends; a task that runs twice finds that and stops. When the provider says no, it is taken back.
Only when a message surely did not go out, and for a passing reason, it is tried again, after one and five minutes. Our team sees on the
order which ways a notice took.

**6. Providers sit behind small interfaces** (`services/channels.py`). There is one adapter each: [Termii](https://developers.termii.com/messaging-api)
for text messages, any SMTP server for e-mail, and [message templates](https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/overview)
for WhatsApp. Termii's "dnd" route is the one for service messages: on the other one MTN blocks messages between 8 in the evening and 8 in the
morning, and numbers on do-not-disturb get none.

**7. One number between customer and rider** (`services/calls.py`). With `CALL_MASKING_NUMBER` both see that number instead of each
other's. A phone provider that is asked to connect a call asks us (`POST /v1/webhooks/calls`), and we answer with the number to
put it through to: by the number the caller calls from, and only while a delivery is under way. Which provider it will be is open; we wrote
no adapter from memory, because we could read no provider's documentation. Without the number everything is as before: customer and
rider see each other's number while the rider has the order, and not a minute longer.

## Consequences

- A server in the cloud does not start with a way that is half set up. In production that is found at the release and not by a customer.
- Text messages, e-mail and calls bring costs and contracts, which are the owner's decision. `docs/DEPLOYMENT.md` §4b lists what each one needs.
- A WhatsApp template must be written and approved at Meta first: one with two gaps, the title and the news.
- Someone who fakes the number they call from could be put through to a customer or rider. They never learn the number, and only
  during that delivery.
