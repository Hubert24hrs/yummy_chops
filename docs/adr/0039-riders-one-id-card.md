# ADR-0039: A rider is verified with one valid ID card

- **Status:** Accepted (replaces the list of documents in ADR-0027; its way of checking stays)
- **Date:** 2026-12-25
- **Context owner:** the owner, 2026-12-25: "for a rider to be verified, its needs to submit just one valid ID card"

## Context

Becoming a rider took a permanent address, the NIN, two guarantors with their details, and seven photos: the plate
number, the Hackney permit, a rider's card or licence, the bike, two signed guarantor forms and a selfie. It is a lot to
collect for somebody who wants to start work, and a lot of personal data for Yummy Chops to keep.

## Decision

1. **One photo of one valid ID card.** The rider says which card it is and takes a photo of it:

   | Kind | Shown as |
   |---|---|
   | `national_id` | National ID card or NIN slip |
   | `drivers_licence` | Driver's licence |
   | `voters_card` | Voter's card |
   | `passport` | International passport |

2. **The team still checks by hand** on the Command Centre's page Riders' ID cards: the photo can be read, the name is the one
   they signed up with, and the card has not expired. Then **Verify rider**, or **Ask for a new photo** with a note that
   the rider reads. Only a verified rider can go online, as before.
3. **Nothing else is asked for.** The guarantor form's page is gone. Photos of the other kinds are refused ("Only a
   photo of your ID card is needed now. Please update the app.").
   A rider without a photo of an ID card cannot be verified, and "Activate" on the Riders page only ends a suspension:
   nobody goes online without this check. Somebody whose sign-up was turned down can sign up again and starts afresh.
   Somebody who is suspended cannot: that is for our support team.
4. **Riders who are verified stay verified**, whatever they sent. Documents from before stay with their KYC, and only
   the reviewing team can open them ("Sent before").
5. The rules for files are unchanged: through the API, JPEG, PNG or WebP up to 5 MB, kept privately, readable by the
   rider and the reviewing team only.

## Consequences

- Signing up takes minutes, and Yummy Chops keeps less personal data.
- Less is known about a rider: no guarantor to call when something goes missing, no proof of a Hackney permit or of who
  owns the bike. Permits stay the rider's own duty; whether Yummy Chops must check them is a question for the lawyer
  (docs/PLAY_STORE.md). The same review step can take one more document later.
- A photo of a card does not prove that the person holding the phone is the one on the card. A paid identity check can
  be added behind the same step.
