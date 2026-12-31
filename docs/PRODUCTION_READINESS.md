# Production readiness checklist

Legend: ✅ done and verified · 🟡 implemented, needs cloud/credentials to verify · ⬜ not started · 👤 needs you

## Core platform
- ✅ Deterministic pricing (kobo), quotes with TTL, re-validation at order time (price/availability/hours)
- ✅ Order state machine (17 states) with actor rules, reasons, guards; exhaustive unit tests
- ✅ Idempotency keys for order creation, checkout and payouts
- ✅ Double-entry ledger, DB-enforced append-only + balance trigger (verified on PostgreSQL 16)
- ✅ Alembic migration verified: upgrade → `alembic check` (no drift) → downgrade → upgrade
- ✅ Transactional outbox, idempotent event handlers, sweeper job for lost events
- ✅ Firestore adapter (contract tests pass against the Firestore emulator in CI)
- ✅ Pub/Sub event bus and Cloud Tasks timers, in use on the online test server
- ✅ An order, a payment or a refund that stands still opens an alert in the Command Centre, which comes back until the
  matter is settled ([ADR-0040](adr/0040-reliable-orders.md))
- ⬜ Load testing (target: 50 orders/min, p95 < 500 ms on quote/checkout)

## Payments
- ✅ Paystack + Flutterwave adapters tested against documented request/response formats (mocked HTTP)
- ✅ Webhook signature verification (HMAC-SHA512 / verif-hash), duplicate suppression, server-side verify
- ✅ Amount/currency mismatch → payment flagged, never fulfilled; orphaned payments auto-refunded
- 🟡 Paystack test mode on the online test server: checkouts and payment checks work (25–26 Nov), and Paystack's
  signed webhooks are accepted. Still to see: a webhook confirming a payment made on that server (the only one so
  far was for a payment it did not know, most likely one made on the owner's computer)
- ✅ A live key (`sk_live_`) is refused anywhere but production, and a test key in production (`config.py`,
  `tests/unit/test_unsafe_settings.py`); the local launcher refuses live keys
- 👤 Confirm merchant settlement terms, refund API access and fund-holding compliance with Paystack / counsel
- ✅ Every night our books are compared with Paystack's lists of payments, refunds and fees
  ([ADR-0041](adr/0041-refund-rules-and-daily-check.md)). Days with payments through Flutterwave are marked "not compared"
- ⬜ What Paystack transfers to the company's bank account, and VAT paid to the tax office, are not on the books yet:
  agree with the accountant how to keep them

## Security
- ✅ Firebase ID token verification (revocation check), RBAC with 10 roles, restaurant/rider data isolation
- ✅ Deny-by-default Firestore & Storage rules (emulator tests pass in CI)
- ✅ Rate limits, input validation, audit log, security headers, CORS allow-list, internal OIDC auth
- ✅ AI safety: tool allow-lists per agent and role, approval interrupts, prompt-injection guard, redaction of card and
  bank account numbers and delivery codes, tokens never checkpointed, thread isolation (tested)
- ✅ WhatsApp channel: signed webhooks, number linking by one-time code, customer-only channel tokens, an
  App Check exemption limited to the agents service account (which cannot call `/internal/*`)
- 👤 Enable App Check enforcement in production (`APP_CHECK_ENFORCED=true`) after registering apps
- 🟡 Websites send App Check tokens (reCAPTCHA Enterprise) once `APP_CHECK_SITE_KEY` is set; verify with a real
  key
- 🟡 Mobile apps send App Check tokens (Play Integrity) in the bundles for Google Play; verify with an app from
  internal testing ([DEPLOYMENT.md](DEPLOYMENT.md), section 6)
- ✅ Audit of the whole platform on 24–25 Dec 2026, with tests for what was corrected ([PROGRESS.md](PROGRESS.md))
- ⬜ External penetration test / OWASP ASVS L2 review; SAST in CI (Dependabot alerts are on)
- ⬜ Distributed rate limiting (current limiter is per instance)

## AI
- ✅ LangGraph orchestrator, 8 agents, 50 tools, approvals, Postgres/SQLite checkpointers, cost tracking
- ✅ Tool schemas convert to Gemini function declarations (offline test)
- 👤 Online Yummy runs Gemini on Vertex AI with its own identity, so it needs no key: put a fixed Gemini Flash model into the
  secret `gemini-model` ([DEPLOYMENT.md](DEPLOYMENT.md) section 1), then try a conversation with every kind of request on the
  test server. `pytest -m live_gemini` does one with a key of Google AI Studio
- 👤 Yummy on WhatsApp: Meta account, number, keys and templates, and approval of Meta's messaging charges
  ([DEPLOYMENT.md](DEPLOYMENT.md) section 4a)
- ⬜ Evaluation set (routing accuracy, tool-call accuracy, refusal quality) before each model change
- ⬜ LangSmith tracing in staging

## Apps
- ✅ Customer web, partner dashboard, command centre: production builds + type checks; customer flow, partner
  dashboard (order board incl. reject/refund and pickup handover, menu editor, hours, insights, pause) and admin
  finance verified manually in a browser against the local stack; partner and command centre layouts checked at
  phone, tablet and desktop widths
- ✅ Flutter customer & rider apps: analyze clean, widget/unit tests; browser builds of both verified against the API;
  the tester apps run on the owner's phone
- ✅ Every answer Yummy writes can be reported in the app and on the website (Google Play asks this of apps with AI answers)
- 👤 Firebase app registration (`flutterfire configure` or dart-defines), Android signing keystore, iOS signing
- 🟡 **Notifications in both apps** (new jobs with a ring, order news, refunds, answers from customer care;
  [ADR-0037](adr/0037-phone-notices.md)): covered by tests, and Google accepts the messages. Still to see and hear on a
  real phone, also with the app closed
- ⬜ Real food photography (restaurant uploads), offline caching in the apps
- ⬜ Accessibility audit (screen readers, contrast in dark mode) and device testing on low-end Android

## Maps

- [x] Google Places (New), Geocoding and Routes called only by the API with a server key; keyless fallback is
  labelled as estimates ([ADR-0014](adr/0014-google-maps-platform.md))
- [x] Delivery fees on measured road distance, stored on the quote (orders re-price the same)
- [x] Rider location privacy enforced by the API (offline refused, idle ~1 km, precise only on a delivery)
- [x] Cost controls: field masks, session tokens, caches, daily cap, traffic-aware switch, live ETA refresh
- [ ] Server key in Secret Manager, APIs enabled, quotas and a billing budget with alerts (owner)
- [ ] Restricted Android/iOS/browser keys if map tiles are wanted; test on a device with release signing
- [ ] Smoke test with a real key in dev (billable, needs approval) and compare quoted fees with real trips
- [ ] Legal review of the Google Maps Platform terms (caching, attribution)

## Operations & compliance
- ✅ Dockerfiles, CI, manual deploy workflow, bootstrap & deploy scripts, rollback procedure documented
- 🟡 The three websites run on Vercel (yummy247.com, partner. and admin.), the API and Yummy on Cloud Run in the test
  project `yummy-chops-dev` ([DEPLOYMENT.md](DEPLOYMENT.md) section 8); there is no production project yet
- 👤 Production GCP project, billing, budgets; run bootstrap; add secrets; first deploy (the test project was set up
  on 25 Nov 2026)
- ✅ The first day rehearsed from an empty database: a real shop from application to first delivered order
  (`tests/integration/test_empty_start.py`; [DEPLOYMENT.md](DEPLOYMENT.md), "The first day of production")
- 👤 Alarms that wake somebody: the Command Centre rings for orders, payments and refunds that stand still, but only where it
  is open. `infra/scripts/alarms.sh` makes the alarms for the rest of the time (urgent alerts, a rider's emergency, jobs that
  fail, events that were given up, 5xx). To do for each environment: run it with the address of whoever is on call, and add
  their phone ([DEPLOYMENT.md](DEPLOYMENT.md), section 4c). It has not been run on Google Cloud yet
- 👤 A budget with an alert for the cost of Yummy's AI model (Billing → Budgets & alerts)
- ⬜ Backup restore drill; incident runbooks; on-call rota
- 👤 NDPA: privacy notice (including what Meta processes for WhatsApp chats), DPIA, DPO, data-processing agreements, cookie policy; legal review of terms

## Going live with payments

Checked on 23 Dec 2026. The Paystack integration is built and works in test mode; what is left is launch work, in
this order:

1. 👤 **Activate the Paystack business** on the dashboard's Compliance page (for a registered business in Nigeria:
   tax ID, CAC status report, beneficial owners, settlement bank account). Paystack's merchant terms also require the
   website to show, for every sale: the official business name, what is sold, a return and refund policy, customer
   service contacts, an address, a delivery policy and a data protection policy. Published today: the privacy policy
   and customercare@yummy247.com. Written but hidden until the owner's facts and a lawyer's approval are in
   `apps/web/src/lib/legal.ts`: the terms of service and the refund and delivery policies.
2. 👤 **One test payment in the online tester app**: pay with Paystack's test card, wait a minute on the "Return to
   the Yummy Chops app" page before going back to the app, and note the time. In the server's log the Paystack
   webhook for that reference should answer 200, with no "webhook for unknown reference" warning, before the app's
   own check.
3. 👤 **A production environment** (a new Google Cloud project, paid: approve the cost first): no demo shops or demo
   jobs, a standby database with a quiet maintenance window, backups, monitoring and alerts (5xx, webhook failures,
   stuck orders), App Check enforced, and api.yummy247.com / assistant.yummy247.com mapped. Never put a live key on
   `yummy-chops-dev`: its shops are invented and run by a job every minute.
4. 👤 **App Check in the phone apps** (Play Integrity): built; register both apps in the Firebase console and link the
   project in Play Console ([PLAY_STORE.md](PLAY_STORE.md), section 4), then check it with an app from internal testing.
5. 👤 **Real shops and riders** (the pilot), with real menus, prices and bank accounts.
6. 👤 **Legal and money rules:** terms, refunds, NDPA items, Paystack's settlement and refund terms; the
   courier licence (NIPOST) and the states' rules for delivery bikes; the PCN licence before pharmacies open;
   Vercel Pro (Hobby is non-commercial only) and two-step sign-in on every account.
7. Then the owner puts the live secret key (`sk_live_...`) into the production project's Secret Manager
   (`paystack-secret-key`) themselves, never through a chat; sets the webhook to
   `https://api.yummy247.com/v1/webhooks/paystack` in Paystack's dashboard; and we make one small real payment and
   refund it before opening the doors.
