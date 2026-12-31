# Google Play: what is left, and how to publish

Checked on 25 December 2026, against the code and Google's own help pages (sources at the end). Two apps:

| App | Package | Category |
|---|---|---|
| Yummy Chops (customers) | `com.yummy247.app` | Food & Drink |
| Yummy Chops Rider | `com.yummy247.rider` | Business |

Already in place: an organisation account on Google Play (Google's rule of 12 testers for 14 days is for new personal
accounts), upload keys, signed bundles from one command, Android 16 as the target (API 36, needed since 31 August 2026),
libraries ready for 16 KB memory pages, account deletion in both apps and at https://yummy247.com/delete-account, the
privacy policy, the location notice in the rider app, a Report button under Yummy's answers, and the store icons and
banners (`assets/store`).

## 1. Before customers can download the apps

"You" is the owner. The facts only the owner knows are collected in a private sheet, never in this public repository.

### The business

| # | What | Who |
|---|---|---|
| 1 | Company name, RC number, address, customer care phone. The terms, refund and delivery pages stay hidden until these, the nine rules in `apps/web/src/lib/legal.ts` and the approval date are there | You, with a lawyer |
| 2 | Licences: ask about the courier licence (NIPOST), delivery bikes in Lagos and Enugu, and data protection (NDPC). Pharmacies (PCN licence) stay closed until there is a clear yes. Whether riders' permits must be checked, now that one ID card is enough ([ADR-0039](adr/0039-riders-one-id-card.md)) | You, with a lawyer |
| 3 | Paystack business activated (it checks the policy pages of the website) | You |
| 4 | A first group of 3 to 5 shops and about 5 riders in one area, with real menus and photos | You |
| 5 | Prices, limits and opening hours confirmed, and one promise the pages make: applications answered within 2 business days; who works in the Command Centre | You |

### The software

| # | What | Who |
|---|---|---|
| 6 | **App Check in both apps** (Play Integrity): built, and on in the bundles for Google Play. It can only be tried once the apps are in Play's internal testing. Left: step 5 of section 4 | You click, code checks |
| 7 | **Notifications in both apps**: built on 25 December ([ADR-0037](adr/0037-phone-notices.md)). New jobs ring; order news, refunds and answers from customer care come to the phone. Online since 25 December. Left: see and hear it on a real phone, also with the app closed | You |
| 8 | **A production server** with an empty database, backups and alerts ([DEPLOYMENT.md](DEPLOYMENT.md), "The first day of production"). Paid: about $430 to $820 a month at 300 orders a day, less at the start ([COST_ESTIMATE.md](COST_ESTIMATE.md)) | You approve the cost, then code |
| 9 | Vercel Pro for the websites ($20 a month): the free plan is for non-commercial use only | You |
| 10 | One online test payment, then one small real payment with a refund ([PRODUCTION_READINESS.md](PRODUCTION_READINESS.md), "Going live with payments") | You |
| 11 | A full round on two or three real phones, one of them cheap and old: order, pay, deliver, withdraw. On the cheap one also the photo of the ID card: a phone with little memory may close the app while the camera is open, and then the photo has to be chosen from the phone | You, with a checklist |

### Google Play itself

| # | What | Who |
|---|---|---|
| 12 | Create both apps in Play Console and upload the first bundles to **internal testing** (section 4) | You click, code builds |
| 13 | Add Play's signing fingerprint to Firebase and to the Google Maps key, or Google sign-in and maps fail in apps installed from Play | Code, with your console |
| 14 | Store page: texts, icon, banner, at least four phone pictures (section 2) | Texts and pictures prepared; you approve |
| 15 | The forms under "App content" (section 3) and a short video of the rider app for the location form | Answers below; you send them |
| 16 | One customer and one active rider account for Google's testers on the production server | Code |

**Can wait until after opening:** iPhone apps (Apple account, $99 a year), Yummy on WhatsApp (Meta account), interstate
waybills (real hubs and transport companies), pharmacies, a load test and an outside security test (before big
advertising).

## 2. The store page

| Field | Rule | Customer app | Rider app |
|---|---|---|---|
| App name | up to 30 characters | Yummy Chops: Food & Delivery | Yummy Chops Rider |
| Short description | up to 80 | Order food, groceries, beauty and packages in Lagos and Enugu. | Deliver with Yummy Chops: accept jobs, follow the route and get paid. |
| Full description | up to 4,000 | in the owner's sheet | in the owner's sheet |
| Icon | 512 × 512 PNG, up to 1 MB | `assets/store/yummy-chops-icon-512.png` | `assets/store/yummy-chops-rider-icon-512.png` |
| Banner ("feature graphic") | 1024 × 500, no transparency | `assets/store/yummy-chops-banner-1024x500.png` | `assets/store/yummy-chops-rider-banner-1024x500.png` |
| Phone pictures | at least 2; 4 or more at 1080 pixels are recommended | from the app with real shops: home, a shop, checkout, the rider on the map | from the app: online, a job, the route, earnings |
| Contact | email required; phone and website optional | customercare@yummy247.com, https://yummy247.com | the same |

Rules for the texts: no prices that may change, no "best" or "number 1", and **no word about pharmacies or medicines**
until the licence is there. No pictures of the invented demo shops.

## 3. App content: answers for the forms

Every answer must be true on the day it is sent. The table is right for opening with pharmacies closed.

| Form | Customer app | Rider app |
|---|---|---|
| Privacy policy | https://yummy247.com/privacy (also linked in the app) | the same |
| Ads | No ads | No ads |
| Sign-in details | An account is needed for orders. Give the tester's email and password, in English, valid at any time and from any country | The same, with an approved rider. Write that jobs only appear while a shop has an order, and add the video |
| Target age | 18 and over. The privacy page now says "not for children under 13": bring both in line with the age limit in the Terms | 18 and over |
| Content rating | Not a game. No violence, sex or gambling. Users cannot message each other. Customers rate a shop and may add a comment; other customers see only the stars. Friends in one group order see each other's names and dishes. The rider's position is shown to the customer during a delivery. Say yes to alcohol only if a shop may sell it | Not a game. Shares the user's position with the customer during a delivery |
| Answers written by AI | Yummy writes answers with AI. Under each answer is **Report** (offensive, wrong, something else): it reaches customer care without leaving the app, which Google asks of apps like this | No AI |
| Financial features | "Rewards, points, frequent flier miles, and other incentives" (Yummy points). Not "digital wallets": the app keeps no balance ([ADR-0038](adr/0038-everything-paid-in-the-app.md)) | "My app doesn't provide any financial features" |
| Health | "Nutrition and Weight Management", because customers can save allergies and a diet that Yummy respects. When pharmacies open, add "Medication and Treatment Management" | "My app doesn't provide any health features" |
| Location while the app is not in front (foreground service) | Not used | Used: type "location". Reason: the customer follows the delivery and the nearest rider gets the job. Only while online or on a delivery, with a notification that stays visible. Needs a short video: go online, lock the phone, show the notification, finish, go offline. The app never asks for the "allow all the time" permission |
| Advertising ID | Not used (no such permission in the app) | Not used |
| News, government, COVID-19 | No | No |

### Permissions, and why each is there

| Permission | Customer app | Rider app |
|---|---|---|
| Location | "Use my location" in the address search; asked when tapped, never in the background | To offer jobs nearby and show the customer where the order is; the app says so before the phone asks |
| Foreground service (location) | – | Keeps sharing while Google Maps is in front, only while online |
| Notifications | Order news, refunds, answers from customer care; asked on the page of an order that is under way, once | New jobs (with a ring), changes to a delivery, payouts, and the "You're online for deliveries" notice; asked when going online |
| Vibration | With a notification | With a notification; longer for a new job |
| Microphone | Speaking to Yummy instead of typing; asked when the microphone is tapped | – |
| Fingerprint | Locking the app, if the customer switches it on | – |

**Paying through Paystack is right.** Google's own payment system must not be used for physical goods and for services
such as food delivery. For the Plus membership Google's page gives no direct example: Plus gives free delivery and a lower
fee on physical orders, so describe it only that way.

### Data safety

Common answers: data is encrypted on the way (yes); people can ask for deletion (yes,
https://yummy247.com/delete-account); nothing is sold; nothing is used for advertising. Google doesn't count it as
"sharing" when a provider works for us (Google Cloud, Paystack) or when the user starts it and expects it, as with the
shop and the rider of an order.

| Data (Google's names) | Customer app | Rider app |
|---|---|---|
| Name, Email address, Phone number, User IDs | Collected: account, orders | Collected: account, jobs |
| Address | Collected: delivery addresses | Collected: the home address given when signing up |
| Other info | Not collected | Collected: which ID card it is, vehicle |
| Approximate and precise location | Collected only when the customer taps "Use my location"; optional | Collected while online or on a delivery; needed for the job |
| User payment info | Collected: a bank account, only when a refund needs one (it goes to Paystack; we keep the bank's name and the last four digits). Cards are typed on Paystack's page, which the app only shows | Collected: the bank account for withdrawals |
| Purchase history | Collected: orders | Not collected |
| Other financial info | Collected: points | Collected: earnings |
| Health info | Collected: allergies and diet; optional | Not collected |
| Other in-app messages | Collected: chats with Yummy, support messages | Collected: support messages, reports about a delivery, emergency alerts |
| Photos | Collected: up to four photos in a request for help; optional | Collected: one ID card (needed); a photo at the door and photos in a request for help (optional) |
| Other user-generated content | Collected: reviews; optional | Not collected |
| Other actions | Collected: favourite shops; optional | Collected: jobs taken, declined and given back |
| Voice or sound recordings | Not collected: the phone turns speech into text | Not collected |
| Diagnostics | Collected: the error when a phone cannot register for notifications | the same |
| Device or other IDs | Collected: the Firebase installation ID, the address notifications are sent to. Kept with the account until the person signs out, turns notifications off (noticed when the app is next opened) or deletes the account | the same |

Yummy, the assistant, uses Google's Gemini on our own Google Cloud project; the chats don't train Google's products.
Google's sign-in library sees the phone's internet address and app version to stop abuse, and Firebase keeps an
installation number that, Google writes, does not identify a person or a phone. Signing out or deleting the account ends
its link to that person; the customer app then goes on as a guest, and with notifications on the number is kept for that
guest account.

## 4. Step by step in Play Console

1. **Create app**, twice: name, English (United Kingdom), App, Free. An app that was once free can't become paid later.
2. **Upload keys** are ready outside this repository. Keep a copy in a second safe place.
3. Build: `node scripts/build-play-bundle.mjs --server production --build-number 2` (every upload needs a higher number).
   It refuses to build while the server doesn't answer, still has demo shops or has no real payments. For a first look
   without production: `--server test`, for internal testing only.
4. **Test and release → Internal testing**: upload, add up to 100 testers by email, install through the link on a phone.
5. **App integrity**: copy the SHA-1 of the app signing key into both Firebase Android apps and the Google Maps key.
   For App Check: in Play Console under **App integrity → Play Integrity API** link the Google Cloud project of the
   server the bundle is for; in the Firebase console under **App Check → Apps** register both Android apps with **Play
   Integrity** and the SHA-256 of the app signing key. Until then the apps work with the test server only, because the
   production server refuses requests without this proof.
6. Fill in **App content** (section 3) and the **store page** (section 2).
7. Send for review. A first review can take several days; plan at least two weeks before the opening day.
8. **Production** for Nigeria only, starting with a small share of users, and watch crashes and orders before raising it.

## Sources

[Set up your app](https://support.google.com/googleplay/android-developer/answer/9859152?hl=en) ·
[App content](https://support.google.com/googleplay/android-developer/answer/9859455?hl=en) ·
[Sign-in details](https://support.google.com/googleplay/android-developer/answer/15748846?hl=en) ·
[Graphics](https://support.google.com/googleplay/android-developer/answer/9866151?hl=en) ·
[Data safety](https://support.google.com/googleplay/android-developer/answer/10787469?hl=en) ·
[Account deletion](https://support.google.com/googleplay/android-developer/answer/13327111?hl=en) ·
[Financial features](https://support.google.com/googleplay/android-developer/answer/13849271?hl=en) ·
[Health apps](https://support.google.com/googleplay/android-developer/answer/14738291?hl=en) ·
[Foreground services](https://support.google.com/googleplay/android-developer/answer/13392821?hl=en) ·
[AI-generated content](https://support.google.com/googleplay/android-developer/answer/13985936?hl=en) ·
[User-generated content](https://support.google.com/googleplay/android-developer/answer/9876937?hl=en) ·
[What Firebase collects](https://firebase.google.com/docs/android/play-data-disclosure) ·
[Payments](https://support.google.com/googleplay/android-developer/answer/9858738?hl=en) ·
[Payments explained](https://support.google.com/googleplay/android-developer/answer/10281818?hl=en) ·
[Target API level](https://developer.android.com/google/play/requirements/target-sdk) ·
[Page sizes](https://developer.android.com/guide/practices/page-sizes)
