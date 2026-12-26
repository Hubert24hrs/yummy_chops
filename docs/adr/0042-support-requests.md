# ADR-0042: Support requests that somebody answers, and the people behind them

- **Status:** Accepted
- **Date:** 2026-12-25
- **Context owner:** the owner's upgrade brief of 2026-12-25: a complaint gets a number, an answer in time, and the right person;
  nobody has to tell the same story twice
- **Relates to:** ADR-0008 (Yummy), ADR-0035 (account deletion), ADR-0040 (alerts for the team), ADR-0041 (refunds by rule)

## Context

A support ticket was one text and one answer. A second message meant a second ticket. A customer could not say which of the things was
missing or send a photo, nobody knew how long tickets waited, and an answer was lost when somebody changed the status after it. Shops
never heard what customers said about them. Riders and shops had no way to ask in their own apps. Our team could not look a
customer up, and staff roles needed a script.

## Decision

**1. One request, one conversation** (`domain/support.py`, `services/support.py`). A request has a reference people can read out
(`HELP-7K2M9Q`; like the code of an order, one that nothing else has), what it is about, the things of the order it is about, up to four photos, and messages both ways. Whoever asked can
write more, add a photo, pass it on, open it again (three times, within `support.reopen_days`) and rate how it went. The answer says what
is possible now (`can`), so clients do not repeat the rules. The same words about the same things of the same order within ten minutes are
one request: the phone sent them twice, perhaps at the same moment. The same words about another dish are another one.

**2. Customers, riders and shops ask in the same way.** `role` says as what. A list shows the requests of one role only: somebody who
rides and also orders does not see both mixed, and our answer goes to the app or website it was asked in. Only the customer of an order
asks about it as a customer: a complaint counts for the shop or the rider it is about. A rider whose account is suspended can still ask.
That it has arrived is told like an answer, with its number and when they hear from us.

**3. In time means something.** The owner's settings say how soon each priority is answered and solved (`support` in the operations
document: 15 minutes to 2 days for an answer). A request past its time is passed on once, by itself, with a line in the audit log, and
our team gets one alert for all that wait for somebody senior (`requests_waiting`, ADR-0040). One more of them makes it stand out
again, also when a colleague is on the alert or has closed it. The person who asked is told honestly when
it takes longer. `GET /v1/admin/support/stats` shows how the desk is doing.

**4. Who sees what.** Whoever asked sees their messages and our answers, not our notes or how urgent we find it. The shop sees complaints
about its orders without who the customer is (phone numbers and email addresses in the text are hidden) and can say what happened; that
goes to our team, not to the customer. Our team sees everything, except that alerts about money are for those who look after it.

**5. Money back from a request follows ADR-0041.** The refund belongs to the request, and the customer reads its steps there. When
finance does not agree, the request opens again with a note, so nobody was promised something that never comes. An answer with money
back that could not be saved can be sent again: the request knows which step of the order asked for its money, and asks once.

**6. "I did not receive it" is a request too.** When a customer says so on the order page, the order goes under review and a request
with their words is opened by itself, high up on our team's list; the customer follows it like any other. They have at least 48 hours
to say so (`cancellations.dispute_hours`): the refund policy promises that, so the owner can set more but not less. The money moves only when our
team has decided: everything goes back, or the order stands. An order that is under review for four hours without a decision becomes an
alert (`under_review`, ADR-0040), whoever stopped it.

**7. Finding a customer** (`services/people.py`). By phone number (however it is written), email address, order code or the beginning of a
name. Their page has the last orders, requests, refunds and what they were told. What they eat and can't eat is not on it. What is
searched for is sent as a body, because request addresses are logged. Who searched, how many they found and who opened which page is in
the server's log. After 30 searches in a row there is one more every 20 seconds: enough to help people, too few to copy the list.

**8. Blocking.** A blocked customer places no new orders and pays for none (403 `account_blocked`, with how to reach us). What is paid
goes on, and they can write to us. The reason stays with the team, and the audit log has who did it. The block is kept apart from the
profile, which its owner can read and change.

Whoever signs out is a new guest (ADR-0032), so a block also knows the account's phone number and e-mail address, or the numbers a
guest gave with their orders. They are kept as marks (an HMAC with `CODE_PEPPER`): two can be compared, none can be read back. An order
is refused when the account, or the number given for the door or for the sender of a package, has such a mark; a package may be sent to
somebody we have blocked. The block outlives a deleted account, without the name. Our team finds it by searching for the number, and
lifting it on one account lifts it for the number.

**9. The team's own page.** An administrator finds somebody by the address of their account and gives or takes roles on our team; what the
person is as a rider or at a shop stays. An address nobody has confirmed gets no new role; taking one away always works, and signs the
person out.
The first administrator still comes from `scripts/staff_roles.py`, and is on the list once they have opened the Command Centre.

## Consequences

- Deleting an account also removes what the person wrote in its requests, with the photos. Our answers and the shop's stay, without
  the names, numbers and streets we know of (ADR-0035).
- Old requests get their reference from their id; their one answer is shown as a message.
- New Firestore indexes for `support_tickets` have to be there before the server that uses them.
- Names are searched by the beginnings of their words, which are kept next to the name. A profile from before is found by name once its
  owner has opened the app again; by number, address and order code it is found at once.
- Tickets are answered in the app. By email or WhatsApp it is a person who writes: there is no automatic mail yet.
