# ADR-0037: Notifications on phones

- **Status:** Accepted. Online since 2026-12-25 and covered by tests; Google accepts the messages, and a phone's screen
  is still to confirm them
- **Date:** 2026-12-25
- **Relates to:** ADR-0010 (tasks), ADR-0031 (rider trips), ADR-0032 (guest mode), ADR-0035 (privacy)

## Context

The server had about 30 things to tell people and could hand them to Firebase Cloud Messaging (FCM), but no app gave it
a phone to send them to. A rider heard of a job only with the app open, and an offer lasts 45 seconds.

Google is moving FCM from registration tokens to Firebase installation IDs and will remove the tokens. An app must not mix
the two, so a new one starts with installation IDs.

## Decision

**1. Every message has a kind.** `services/api/src/gudmeal_api/domain/notices.py` says for each which app shows it, how
it sounds, how long it is worth delivering and which older one it replaces.

| Kind | App | Channel | Still sent after | A tap opens |
|---|---|---|---|---|
| `order` | customer | Your orders | 2 hours | the order |
| `group_order` | customer | Your orders | 2 hours | the group order |
| `plus`, `rewards` | customer | Your account | 1 day | that page |
| `support` | where it was asked (`role` in its data): customer, rider or the partner website | Your account | 1 day | the request |
| `application` | both | Your account | 1 day | the text |
| `job_offer` | rider | New jobs, with its own ring | until the offer ends | the offers |
| `job` | rider | Your deliveries | 2 hours | the delivery, or the text when it is over |
| `rider_bank`, `rider_payout` | rider | Your account | 1 day | Earnings |
| `rider_kyc` | rider | Your account | 1 day | the checks |
| `business` | both | Your account | 1 day | the text (a shop's bank account was changed) |
| `shop` | the partner website: in the list of everybody who works at the shop, and in browsers that were registered for it ([ADR-0043](0043-shop-and-rider-records.md)); while it is open it shows new orders, and rings, by itself | – | 2 hours; a new order only until it has to be answered | the shop's orders |

Since [ADR-0044](0044-reaching-people.md) some news also goes out by text message, e-mail or WhatsApp where those are set up, and people can
switch off notices about points and Plus.

**2. A phone belongs to whoever is signed in on it.** The app tells the server its installation ID at every start and
sign-in (`POST /v1/me/devices`). The server forgets it when that person signs out or deletes their account, when the app
finds notifications switched off (also if that was done while it was closed), and when Google says the app is gone.
Google is not always right about that ([an example](https://github.com/firebase/firebase-android-sdk/issues/8694)), so
the app says it is there again when it comes back to the front, at most once a minute. At most five phones per person
and app. A phone whose Google Play services are from before March 2026 (version 26.12) may give the app an old-style
token instead of an ID; the server sends to such an address the old way, because [Google takes it only
there](https://firebase.google.com/docs/cloud-messaging/migrate/tokens-to-fids). Signing out also takes that person's
notifications off the phone. If Google gives the app no ID (no Google services on the phone, for example), the app tries
again a few times and tells the server why, which logs it as "phone cannot be told": people do not notice what does not
come.

**3. Sending is a task of its own**, so an order never waits for Google. Google gets 20 seconds for each phone, and a
second try at once when the connection dropped. Phones it could not take at that moment are tried again after one and
five minutes, unless the news is out of date by then or something newer about the same order went out.

**4. New jobs ring.** The rider app has its own ring (6 seconds, made by `scripts/make-notice-sound.py`) and a long buzz.
With the app in front, where Android shows nothing by itself, the app rings. In the background Google's message rings, and
the app only steps in when none came within 3 seconds. A running app takes the notification away when the offer ends; with
the app closed it stays, and a tap then says that the job is no longer available.

**5. A rider whose app went quiet can still get a job.** Dispatch first asks riders whose position is fresh, as before,
looking further each round. Only when none of them can take the job, however far (up to 30 km), it asks a rider who is
online but whose app has not been heard from (closed, or stopped by the phone to save battery), if their phone can be told
and they were near the pickup within the last hour. Once: after an offer they did not answer, not again until the app is
back. An offer that ran out with the app still closed does not lower their acceptance rate: the phone may never have shown
it. An offer names the shop, or for a package only the part of town: it is read on a locked screen by riders who may not
take the job.

**6. We ask when it is clear what for.** Android 13 and later show nothing until the app has asked. The rider app asks when
the rider goes online, and shows a card while new-job notifications are off. The customer app asks on the page of an order
that is under way ("Turn on" or "Not now", once) and has a Notifications line in Profile.

## Consequences

- **A phone keeps the sound and importance a channel was first made with.** Changing one needs a new channel id
  (`jobs_v2`) on the server and in the apps. `services/api/tests/unit/test_notices.py` compares kinds, channels, tags, the
  ring and the Android settings on both sides.
- Google keeps only the newest notification for a phone without a connection. The app shows everything once it is opened.
- **Some phones stop an app completely when it is swiped away**, to save battery: some models of Tecno, Infinix, itel,
  Xiaomi and others ([dontkillmyapp.com](https://dontkillmyapp.com/tecno)). Nothing reaches such an app until it is opened
  again, whoever sends it. Riders with one leave the rider app open in the background, or let it start by itself in the
  phone's battery settings.
- **A tap can lose its page.** When Android has stopped the app in the background but still lists it among the recent apps,
  it drops what was tapped ([a known fault](https://github.com/firebase/firebase-android-sdk/issues/8554)), and the app
  opens on its first page. Riders see the offer there anyway; customers find the order under Orders. A small Android screen
  of our own that writes the tap down would get round it, once notifications have been seen to work on real phones.
- With the test server on this computer there are no messages from Google: the sign-in emulator has no Google project.
  The rider app's own ring works there. Google's are tried with the online test server.
- Text can show on the lock screen, as the phone's owner has set it. Delivery codes are never in a notification.
- **A phone without a connection cannot be signed out completely.** The server hears of a sign-out, or of a lost phone,
  only from the app: until it is opened with a connection again, that phone may still get its last person's messages.
  They can name an order, an amount, the person a package comes from or goes to, a tracking number, a bank account's
  holder and last four digits, or an answer from support. Never a delivery code, a customer's address or a card.
- The same event can come twice from Google's queues. Money news and calls to several people carry a key, so they are
  told once; order news replaces the older one about the same order. Google's message cannot replace one that the app
  itself showed while it was open, so the app's own about an order or a delivery goes after ten minutes.
- iPhones come with the iPhone apps (Apple account). Browser versions of the apps have no notifications. The messages the
  server used to send to a topic for each shop are gone: no app listened to them.
