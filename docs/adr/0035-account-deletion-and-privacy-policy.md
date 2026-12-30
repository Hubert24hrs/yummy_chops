# ADR-0035: Account deletion and the privacy policy

- **Status:** Accepted. There is no wallet that could hold an account back since
  [ADR-0038](0038-everything-paid-in-the-app.md)
- **Date:** 2026-12-11
- **Context owner:** the owner, preparing the customer and rider apps for Google Play.

## Context

Google Play asks two things of every app with accounts before it can be listed: a public privacy policy, and a way
for people to delete their account (and its data) from inside the app *and* from a web page they can reach without
the app. Yummy Chops had neither: the help page had two sentences on privacy, and the account page said "ask us to
delete your account" with no way to do it. The Nigeria Data Protection Act 2023 gives the same rights (erasure,
access); access was already covered by `GET /v1/me/export`.

Deleting an account must not break the books: orders, payments and ledger rows are needed for accounts and tax,
the ledger is append-only, and an order's status only changes through `OrderService.transition`.

## Decision

1. **`DELETE /v1/me`** (`ProfileService.delete_account`, rate limit `account_delete`: 3 tries, then one every
   100 s). It is refused with 409 and a plain-English reason while something still ties the person to the
   platform:
   - an unfinished order (paid and on its way, delivered but not yet completed, refund pending, disputed, or a
     payment started in the last two hours), or a group order that is still open or not finished yet;
   - a payment page for a share of a group order or for Plus, opened in the last two hours;
   - a refund that is not finished yet: afterwards nobody could say where the money should go;
   - money in the Yummy Chops wallet (spend it, or customercare@yummy247.com pays it back);
   - any work role (rider, shop owner/manager/staff, a business owner, anyone on the team), checked in the token,
     the current custom claims, the rider profile and the businesses: these accounts hold earnings, payouts and
     KYC, so customer care closes them by hand;
   - a rider or shop application still being reviewed.
2. Otherwise, in this order:
   - every order of the customer keeps its status, lines, money and version, but loses `customer_name`,
     `customer_phone`, the street, area, instructions, contact phone and place ID of the delivery address (the pin
     is rounded to about 1 km), the names, phones and streets of parcel and waybill parties, where a package was
     collected (the same rounding), and the private delivery codes. This is a field update, not a status change; the
     ledger is never touched;
   - what the person wrote goes as a whole, because any sentence can hold a name or a street: requests to our team with
     their photos, the reason they gave for cancelling, notes on their dishes (also in a friend's group order). What
     others wrote about them stays, without the names, streets, numbers and e-mail addresses we know of: our answers and
     notes, the shop's answer, the history of the order with how our team knew that it had arrived, the reasons on refunds,
     the text of a review. A request that is still open is closed, because nobody is there to read an answer;
   - the answers that the server keeps for a day, for requests that a phone sends twice, are deleted;
   - WhatsApp is disconnected; quotes are deleted; of an application that was turned down only the name of the business and
     the kind of vehicle stay;
   - group orders show "Deleted customer" instead of the name;
   - saved addresses, kept receipts, in-app notifications, the customer profile (name, phone, email, favourites,
     diet, consents) and the `users/{uid}` document (push tokens, devices) are deleted;
   - an audit record `account.deleted` (counts only, no personal data);
   - last, the Firebase Auth user is deleted (`IdentityAdmin.delete_user`; already gone counts as done, so a retry
     after a failure part-way finishes the job). The Auth emulator takes the same call; tests use
     `MemoryIdentityAdmin`.
   Reviews, loyalty points, the Plus membership and what is left of the support requests stay with the bare user id; the
   photo a rider took at the door is deleted ([ADR-0042](0042-support-requests.md),
   [ADR-0043](0043-shop-and-rider-records.md)). A block stays as well, without a name: otherwise deleting the account would
   lift it (ADR-0042, point 8).
3. **Chats with Yummy** live in the agents service, so the apps first call its new `DELETE /v1/threads` (every
   conversation of the caller, one by one as for deleting one), then `DELETE /v1/me`. A failure there does not
   block the account deletion: the API asks Yummy by itself as well, as an event (`account.deleted`) that comes again
   until it worked (30 December 2026).
4. **Website:** Account → "Delete my account" (signed-in, not guests) with a confirm step that says what goes and
   what stays; on success it signs the person out. Public pages: **`/delete-account`** (the URL for Google Play: the
   three ways — app, website, email — what is erased, what is kept and for how long) and **`/privacy`** (what the
   code actually collects, why, who it is shared with, retention, rights, children under 13, contact), linked from
   the footer, the help page, the account page and the sitemap.
5. **Customer app:** Profile → "Delete my account" (only when signed in, not as a guest) with a confirm dialog;
   the 409 message is shown as is; on success the app signs out. Profile also opens
   https://yummy247.com/privacy.

## Consequences

- The Play Console's "Delete account URL" is `https://yummy247.com/delete-account`; its privacy policy URL is
  `https://yummy247.com/privacy`. The Data safety form must match the privacy page.
- Riders, shops and staff are closed by customer care. They ask for it in the rider app (menu → Close my account) or by
  email, as the website's `/delete-account` page explains; `POST /v1/me/closure-request` makes the ticket (24 Dec 2026:
  Google Play wants every app with accounts to let people ask from inside it). A tool for the team to do
  the closing can come later. By hand it means: settle earnings and cash, delete the `rider_kyc` and `rider_banks`
  documents and the KYC files in storage, take the roles away (custom claims, shop staff lists), then the same erasure
  as for a customer.
- Orders of a deleted customer keep a rounded pin and the city: enough for delivery-area reports, not a door.
- The retention period for order and payment records ("usually six years") follows Nigerian tax practice; a job
  that deletes records past it is still to be written.
