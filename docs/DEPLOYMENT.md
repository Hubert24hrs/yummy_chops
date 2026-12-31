# Deployment guide

Live since 2026-11-20: the three websites on Vercel at yummy247.com, partner.yummy247.com and
admin.yummy247.com, and the customercare@yummy247.com mailbox on Zoho Mail (sections 5a and 5b). The API and
Yummy run on the online test server (`yummy-chops-dev`, section 8) since 25 Nov 2026, and the three websites use it:
demo shops, real sign-in and Paystack test mode. These are the steps
to stand up each environment; every billable step is yours to run and approve.

## 0. Prerequisites (per environment: dev, staging, prod)

1. Create GCP projects `yummy-chops-dev`, `yummy-chops-staging`, `yummy-chops-prod` and **add Firebase** to each.
2. Link billing and create a **budget alert** (the bootstrap script prints the command).
3. In Firebase Console:
   - enable Authentication providers: **Anonymous** (every customer starts as a guest: without it nobody can order before
     signing in, and the apps say that they can't connect), Phone, Email/Password and Google
   - register the Android and iOS apps (bundle `com.yummy247.app` / `com.yummy247.rider`)
   - register **one Web app** for the three websites; its `apiKey` and `appId` become GitHub Environment
     variables (section 3)
   - set up App Check: Play Integrity, App Attest, and a **reCAPTCHA Enterprise** key for the website domains
     (section 5)
4. Payment providers: Paystack (and optionally Flutterwave) business accounts; use **test keys** for dev/staging.

## 1. Bootstrap infrastructure

```bash
infra/scripts/bootstrap-gcp.sh yummy-chops-dev europe-west1
```

Add `--with-cloud-sql` to create the PostgreSQL instance (billed hourly — the script asks first). Then
store secrets (never in the repo):

```bash
printf '%s' 'postgresql+asyncpg://gudmeal_api:<password>@/gudmeal?host=/cloudsql/yummy-chops-dev:europe-west1:gudmeal-sql' | gcloud secrets versions add api-database-url --data-file=-
```

Required secrets: `api-database-url`, `agents-database-url`, `agents-checkpoint-url`, `paystack-secret-key`,
`api-code-pepper`, `gemini-model` (Yummy runs Gemini on Vertex AI with its own identity, no key: a pinned stable Flash id — verify with
`services/agents/scripts/check_gemini_models.py`), `channel-token-secret` (a long random value, read by both
the API and the agents service). Optional: `flutterwave-*` (the backup for payments; before you set them read the last points of
[ADR-0041](adr/0041-refund-rules-and-daily-check.md): its days are compared by hand), `google-maps-server-key` (bound by `deploy.sh` as soon
as it has a value; see [GOOGLE_MAPS.md](GOOGLE_MAPS.md)), and the `whatsapp-*` secrets when Yummy on WhatsApp is
switched on (section 4a).

```bash
openssl rand -base64 48 | tr -d '\n' | gcloud secrets versions add channel-token-secret --data-file=-
```

`deploy.sh` also sets the service identities: the agents service calls the API with its own Google-signed token
(`INTERNAL_AUTH_MODE=oidc`), and the API lists that account in `TRUSTED_SERVICE_ACCOUNTS` so Yummy's calls pass App
Check. That list does not open `/internal/*`, which stays limited to `gudmeal-tasks`.

**Service URLs.** Deploys use Cloud Run's deterministic URLs, `https://SERVICE-PROJECT_NUMBER.REGION.run.app`
([`infra/scripts/urls.sh`](../infra/scripts/urls.sh)). They are known before the first deploy, so the OIDC
audience, the CORS origins, the payment return page and the websites' build settings are right from the start.
The bootstrap script prints them.

## 2. Firebase rules and indexes

```bash
(cd firebase && npx firebase-tools@14 deploy --only firestore:rules,storage --project yummy-chops-dev)
infra/scripts/firestore-indexes.sh yummy-chops-dev
```

The second one waits until every index is built. **An API that is newer than the indexes answers some pages with an error**
(Firestore refuses a question whose index is missing or half built), so it comes before the API, with every release. It
deletes nothing: the version before may still need an index that this one does not.

## 3. CI/CD

Every setting of the API, Yummy, the websites and the apps, with its default and where it comes from: [ENVIRONMENT.md](ENVIRONMENT.md).

- `.github/workflows/ci.yml` runs on every push/PR: API on SQLite and PostgreSQL, Alembic, agents, Firebase
  emulator rules tests, web builds, Flutter analyze/tests, and Docker image builds. The API image and the three
  website images are smoke-tested.
- `.github/workflows/deploy.yml` is manual (`workflow_dispatch`) per GitHub Environment. Configure Workload
  Identity Federation for the `gudmeal-deployer` service account and protect `production` with required
  reviewers.

GitHub Environment settings (per environment):

| Kind | Name | Value |
|---|---|---|
| Variable | `GCP_PROJECT_ID`, `GCP_REGION`, `ARTIFACT_REPO` | e.g. `yummy-chops-dev`, `europe-west1`, `gudmeal` |
| Variable | `FIREBASE_API_KEY`, `FIREBASE_APP_ID` | the Firebase Web app's config (public values) |
| Variable | `FIREBASE_AUTH_DOMAIN` | optional; defaults to `<project>.firebaseapp.com` |
| Variable | `APP_CHECK_SITE_KEY` | reCAPTCHA Enterprise site key for the websites; **required for production** |
| Variable | `MAPS_BROWSER_KEY` | optional Maps JavaScript key, restricted to the website domains |
| Variable | `FIREBASE_VAPID_KEY` | optional: the public key for notices about new orders in the shop's browser (Firebase console → Cloud Messaging → Web Push certificates) |
| Variable | `API_URL`, `AGENTS_URL`, `WEB_URL`, `PARTNER_URL`, `ADMIN_URL` | optional custom domains (default: the run.app URLs) |
| Variable | `SUPPORT_PHONE`, `SUPPORT_WHATSAPP`, `SUPPORT_HOURS` | how customers reach the team; an empty number shows as "coming soon" |
| Variable | the settings of §4a and §4b (`WHATSAPP_…`, `TERMII_BASE_URL`, `SMS_SENDER_ID`, `SMTP_…`, `EMAIL_FROM`, `CALL_MASKING_NUMBER`) | optional paid services; each is off while its variables are empty |
| Secret | `GCP_WORKLOAD_IDENTITY_PROVIDER`, `GCP_DEPLOY_SERVICE_ACCOUNT` | Workload Identity Federation (no JSON keys) |

The deploy job builds five images with Cloud Build (API, agents and the three websites), puts the Firestore indexes in
place, runs `alembic upgrade head` as a Cloud Run job, then runs `infra/scripts/deploy.sh`: resource limits, autoscaling
bounds, the Cloud SQL connector, Secret Manager bindings and the five Cloud Run services. Run `infra/scripts/jobs.sh`
afterwards yourself (section 4): the deployer's account may not hand out roles. (The job itself has not been used yet: the
online test server is deployed by hand, section 8.)

## 4. After the first deploy

```bash
infra/scripts/jobs.sh yummy-chops-dev europe-west1
```

It lets `gudmeal-tasks` call the API, makes the Pub/Sub push subscription to `/internal/events` (with a place for events
that were given up, section 4c) and the Cloud Scheduler jobs `relay-outbox`, `reconcile-payments`, `sweep`, `renew-plus`
(daily: reminds Plus members before their membership ends) and `daily-check` (every night: compares yesterday with the
payment provider, works out the records of shops and riders, and deletes old photos of deliveries; ADR-0041, ADR-0043).
**Run it again with every release:** what is there is brought up to date, and a new job starts. When the nightly check has
not run for 36 hours, finance finds an alert about it. Then set the Paystack webhook URL to
`https://<api-url>/v1/webhooks/paystack` and (optionally) restrict by Paystack's source IPs via
`PAYSTACK_WEBHOOK_IP_ALLOWLIST`. Last, `infra/scripts/alarms.sh` with the address of whoever is on call (section 4c).

### The first day of production: an empty database

Production starts without the demo data (`SEED_DEMO_DATA` is refused there), so everything customers see is real. What
is there from the start: the delivery areas of Lagos and Enugu, the default prices and rewards, and package delivery.
Interstate waybills stay "coming soon" until real hubs and carriers are entered. `tests/integration/test_empty_start.py`
rehearses the first shop, the first rider, the first order and the first payout on an empty database.

1. **The first administrator.** The owner signs up at https://yummy247.com with "Continue with Google" (or with an email
   and password, then "Forgot password?" once, which proves the address), then runs, signed in to gcloud:

   ```bash
   services/api/.venv/Scripts/python services/api/scripts/staff_roles.py <project> <the owner's email> super_admin
   ```

   Everybody else on the team signs up the same way, and an administrator gives them their role in the Command Centre → Team.
   The script does it too (`support_agent`, `finance_manager`, `operations_manager`, `marketing_manager`, `hub_agent`; `none`
   takes it away).
2. **Prices and rewards:** check them in the Command Centre → Config and Growth, and publish the owner's numbers.
3. **Shops** apply at https://yummy247.com/partner-with-us; the team approves them (Applications), and each shop enters
   its menu in the partner dashboard, by hand or from the spreadsheet template (ADR-0034), then opens for orders.
4. **Riders** sign up in the rider app, send a photo of one valid ID card, and are approved under Riders' ID cards (ADR-0039).
   They add the bank account their withdrawals go to under Earnings.
5. **Support contacts:** the variables `SUPPORT_PHONE`, `SUPPORT_WHATSAPP` and `SUPPORT_HOURS` (section 3), then deploy;
   until then the phone and WhatsApp show as "coming soon".
6. **Policies:** `apps/web/src/lib/legal.ts` holds what only the owner can give or decide. The terms, refund and delivery
   pages show their full text once every point is filled in and approved.
7. **Hubs and carriers** for interstate waybills: `PUT /v1/admin/config/logistics` (no page for this yet).
8. **What waits for a licence:** pharmacies start closed ([ADR-0036](adr/0036-switches-and-audit-rules.md)). Open them in
   the Command Centre → Config once the owner has the Pharmacy Council's licence.

## 4a. Yummy on WhatsApp (optional; paid Meta service)

WhatsApp Business messaging is billed by Meta per conversation, so it stays off (`WHATSAPP_ENABLED=false`) until
the owner approves the cost ([ADR-0017](adr/0017-assistant-on-whatsapp.md)). To switch it on:

1. In Meta Business Manager: verify the business, add a WhatsApp Business number with an approved display name,
   and create a system user with a **permanent access token** for the WhatsApp Business Account.
2. Store the secrets (the verify token is any long random value you choose):

   ```bash
   gcloud secrets versions add whatsapp-access-token --data-file=-   # paste the system-user token, then Ctrl-D
   gcloud secrets versions add whatsapp-app-secret --data-file=-     # Meta app → Settings → Basic → App secret
   openssl rand -hex 32 | tr -d '\n' | gcloud secrets versions add whatsapp-verify-token --data-file=-
   ```

3. Deploy with WhatsApp on (links in Yummy's messages point to the customer website automatically):

   ```bash
   WHATSAPP_ENABLED=true WHATSAPP_PHONE_NUMBER_ID=<id from Meta> WHATSAPP_BUSINESS_NUMBER='+234 …' \
     infra/scripts/deploy.sh <environment> <project> <region> <repo> <tag>
   ```

4. In the Meta app's WhatsApp → Configuration, set the callback URL to `https://<api-url>/v1/webhooks/whatsapp`,
   enter the verify token, and subscribe to the `messages` field. Meta's verification call must succeed.
5. Check it: send `HELP` from a phone, then link a test account from the app (Profile → Order on WhatsApp).

The bootstrap script also turns on Firestore TTL for `whatsapp_messages` and `whatsapp_link_codes` (field
`expire_at`), so de-duplication records and old link codes delete themselves.

## 4b. Text messages, e-mail, WhatsApp notices and masked calls (optional; paid services)

All off at first ([ADR-0044](adr/0044-reaching-people.md)); the apps' own notices work without them. Each needs a contract that only the
owner can make. **None of them has been tried with a real account yet**: after setting one up, do the check in the last column before telling
anybody that it works.

| What | What you need | Secret in Secret Manager | Settings for `deploy.sh` | Then check |
|---|---|---|---|---|
| Text messages | A [Termii](https://termii.com) account, a sender name they approved, and their "DND" route switched on for it (without that MTN blocks messages at night) | `termii-api-key` | `TERMII_BASE_URL`, `SMS_SENDER_ID` | An order on the website from an account without the app, called off by the shop: the text message arrives |
| E-mail | A mail service that takes mail over SMTP, for an address of yummy247.com (SPF and DKIM as in §5b). A mailbox like Zoho's allows only so many messages a day: enough for the start, not for many orders | `smtp-password` | `SMTP_HOST`, `SMTP_PORT` (587), `SMTP_USERNAME`, `EMAIL_FROM` | An order that is delivered: the e-mail arrives, not in the spam folder |
| WhatsApp notices | §4a, and a message template approved by Meta: category "Utility", text with two gaps, for example `*{{1}}*` and below it `{{2}}` | the ones of §4a | also `WHATSAPP_NOTICE_TEMPLATE`, `WHATSAPP_NOTICE_LANGUAGE` (`en`) | A connected number that switched on WhatsApp news in the profile gets "Rider assigned" |
| Masked calls | A phone number from a provider that asks our server where to put a call through. `POST /v1/webhooks/calls` answers `{"connect_to", "say"}`; most providers want their own format, so a small translation has to be written once the provider is chosen | `call-masking-secret` (32 characters or more; the provider sends it as `X-Call-Token`) | `CALL_MASKING_NUMBER` | A rider with an order calls the number and reaches the customer; after the delivery the call is not put through. Before switching it on, two things have to be written: the rider app's WhatsApp button beside the number has to go (it would open a chat with our own number), and a rider with the orders of two customers has to be put through to the right one (now it is the one whose order changed last: one number per order, or a question with digits) |

Put the secret in first, then deploy with the settings, for example:

```bash
gcloud secrets versions add termii-api-key --data-file=- --project <project>   # paste the key, then Ctrl-D
TERMII_BASE_URL=<from the Termii dashboard> SMS_SENDER_ID=<approved name> \
  infra/scripts/deploy.sh <environment> <project> <region> <repo> <tag>
```

`deploy.sh` replaces all settings on each run, so they have to be given every time (in GitHub: as variables of the environment). The API
does not start when one of them is there and the rest is missing. `GET /v1/config/public` shows under `notices` what is switched on. An
environment from before 2026-12-25 needs the three new secrets first: run `bootstrap-gcp.sh` again, it skips what is there.

## 4c. Watching it: alarms, events that were given up, slow questions

- **Alarms.** The Command Centre rings only where it is open. For the rest of the time:

  ```bash
  infra/scripts/alarms.sh <project> <e-mail address> [channel ...]
  ```

  makes four alarms in Cloud Monitoring, and brings them up to date when it is run again: an alert that became urgent because nobody
  looked after it, or a rider's emergency (the server writes a line of the level CRITICAL for both); a job of the server that fails; an event
  that was given up; more than ten answers with a server error in five minutes. An e-mail wakes nobody: add a phone. Its channel (SMS,
  or the Google Cloud app) is made in the console under Monitoring → Alerting → Edit notification channels, because Google sends a code to it; then
  give its id to the script. Alarms cost nothing until September 2027 at the earliest
  ([prices](https://cloud.google.com/stackdriver/pricing), read on 30 December 2026). The script has been tried against a stand-in only: after the
  first run send a test from the channel's page.
- **Events nobody could handle.** An event that fails ten times goes to `gudmeal-domain-events-dlq`, and the subscription `gudmeal-events-dead` keeps it
  for seven days.
  Read them with `gcloud pubsub subscriptions pull gudmeal-events-dead --limit 20`: the log of the API has the reason under the same time. Most are made
  good by the server itself: the sweep looks every five minutes for orders, refunds and riders that wait for something.
- **An environment from before 2026-12-26** gets this subscription, 60 seconds for each event (with the ten of before, one that takes longer was
  sent a second time while the first was still at work) and the nightly check from `infra/scripts/jobs.sh` (section 4).
- **Slow questions.** The API writes "slow query" to its log when a database takes 0.7 seconds or more: the statement or the collection and the
  fields, never the values. In Logs Explorer: `jsonPayload.message="slow query"`. Query Insights is switched on for new Cloud SQL instances; for one that is there:
  `gcloud sql instances patch gudmeal-sql --insights-config-query-insights-enabled`.

## 5. Websites

**Since 2026-11-20 the live websites are on Vercel (section 5a).** The Cloud Run setup below still works and is
kept as an option: it puts the websites next to the API in one Google Cloud project.

The customer website, the partner dashboard and the Command Centre run on Cloud Run as `gudmeal-web`,
`gudmeal-partner` and `gudmeal-admin`.

- **Image.** [`infra/docker/web.Dockerfile`](../infra/docker/web.Dockerfile) builds one app (`APP=web`, `partner`
  or `admin`) with Next.js standalone output (`BUILD_STANDALONE=true`). It runs `node server.js` as a non-root
  user on port 8080.
- **Settings.** The browser settings (`NEXT_PUBLIC_*`) are compiled in at build time, so every environment has
  its own images. They are the API and Yummy URLs, the site's own URL, the Firebase web config, the App Check site
  key and the optional Maps browser key. Cloud Build gets them from the deploy workflow. They are public by
  design, so never put a secret there. The build stops if a required value is missing. The customer site also
  reads `API_URL` at run time for its server-rendered pages.
- **Service.** Public, scales to zero (production keeps one customer-site instance warm), and runs as the
  role-less `gudmeal-web` service account.
- **API side.** `deploy.sh` sets the API's and Yummy's `CORS_ORIGINS` to the three sites, the payment return page
  to `<website>/checkout/callback`, and `PUBLIC_WEB_URL` and `PUBLIC_PARTNER_URL` (links in messages).
- **Firebase.** Add the three `run.app` hosts (the bootstrap script prints them) to Authentication → Settings →
  Authorized domains, or signing in on the sites fails.
- **App Check.** With `APP_CHECK_SITE_KEY` set, the sites send an App Check token (reCAPTCHA Enterprise) with
  every signed-in API call. The production API enforces App Check, so the deploy workflow refuses a production
  build without the key. Register the key for the Firebase Web app and list the three domains on it.
- **Custom domains**: the owner bought `yummy247.com` on 2026-11-20 ([ADR-0023](adr/0023-yummy-chops.md)). The
  addresses are `yummy247.com` and `www.yummy247.com` (customer website), `partner.yummy247.com`,
  `admin.yummy247.com`, `api.yummy247.com` and `assistant.yummy247.com` (Yummy). The first four point to Vercel
  (sections 5a and 5b). For the API and Yummy, use Cloud Run domain mapping or a load balancer, add their records
  at Namecheap, set the `*_URL` variables and redeploy. Then update the authorized domains, the reCAPTCHA key's
  domains and the Maps browser key's referrers. The support mailbox is `customercare@yummy247.com`
  (`SUPPORT_EMAIL`, the API's default, shown in the apps and by Yummy). Set `SUPPORT_WHATSAPP` and
  `SUPPORT_PHONE` when the real numbers exist; until then they stay empty and show as "coming soon".

To build an image yourself (CI does this for all three with demo settings):

```bash
docker build -f infra/docker/web.Dockerfile --build-arg APP=web --build-arg NEXT_PUBLIC_API_URL=https://<api> \
  --build-arg NEXT_PUBLIC_AGENTS_URL=https://<agents> --build-arg NEXT_PUBLIC_SITE_URL=https://<site> \
  --build-arg NEXT_PUBLIC_FIREBASE_API_KEY=<key> --build-arg NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN=<project>.firebaseapp.com \
  --build-arg NEXT_PUBLIC_FIREBASE_PROJECT_ID=<project> --build-arg NEXT_PUBLIC_FIREBASE_APP_ID=<app id> -t gudmeal-web .
```

## 5a. Websites on Vercel (live)

The owner chose Vercel for the three websites on 2026-11-20. The API and Yummy stay on Cloud Run (sections 1–4).

| Site | Vercel project | Root Directory | Address |
|---|---|---|---|
| Customer website | `yummy-chops-web` | `apps/web` | https://yummy247.com (`www` redirects to it, 308) |
| Partner dashboard | `yummy-chops-partner` | `apps/partner` | https://partner.yummy247.com |
| Command Centre | `yummy-chops-admin` | `apps/admin` | https://admin.yummy247.com |

- **Account and cost.** The owner's Vercel account, signed in with GitHub. It is on the free **Hobby** plan, at
  the owner's choice. Vercel's terms allow Hobby only for personal, non-commercial
  use, so move to **Pro** ($20 per member per month, including $20 of usage) before the platform trades.
- **Builds.** Each project builds from GitHub `main` of `Hubert24hrs/yummy_chops` on every push, and every
  other branch or pull request gets a preview deployment. Each project uses the Next.js preset with the default
  commands. Vercel installs the npm workspaces from the repository root (`package-lock.json`), so
  `packages/ui`, `packages/api-client` and `packages/tokens` are built from source, as in CI. There is no
  `vercel.json` and no `BUILD_STANDALONE`. Hobby runs one build at a time, so a push queues three builds (about a
  minute each).
- **Settings** (Project → Settings → Environment Variables, for Production and Preview). They are compiled into
  the browser code at build time, so they are public: never put a secret in one. After changing a value, redeploy
  (Deployments → ⋯ → Redeploy).

  | Variable | web | partner | admin | Value |
  |---|---|---|---|---|
  | `NEXT_PUBLIC_API_URL` | ✓ | ✓ | ✓ | the online test server (25 Nov): `https://gudmeal-api-347413934838.europe-west1.run.app`; later `https://api.yummy247.com` |
  | `API_URL` (server-rendered pages) | ✓ | | | the same as `NEXT_PUBLIC_API_URL` |
  | `NEXT_PUBLIC_AGENTS_URL` | ✓ | | ✓ | `https://gudmeal-agents-347413934838.europe-west1.run.app`; later `https://assistant.yummy247.com` |
  | `NEXT_PUBLIC_SITE_URL` | ✓ | | | `https://yummy247.com` |
  | `NEXT_PUBLIC_FIREBASE_API_KEY`, `_AUTH_DOMAIN`, `_PROJECT_ID`, `_APP_ID` | ✓ | ✓ | ✓ | the `yummy-chops-dev` web app "Yummy Chops websites" (25 Nov); the four domains are authorized for sign-in |
  | `NEXT_PUBLIC_FIREBASE_VAPID_KEY` | | ✓ | | **not set**. New orders as notices in the shop's browser (ADR-0043): Firebase console → Project settings → Cloud Messaging → Web Push certificates → Generate key pair; the public key goes here. Without it the site rings only while it is open |
  | `NEXT_PUBLIC_APP_CHECK_SITE_KEY` | ✓ | ✓ | ✓ | **not set**: no reCAPTCHA Enterprise key yet |
  | `NEXT_PUBLIC_GOOGLE_MAPS_BROWSER_KEY` | optional | optional | optional | **not set** (schematic maps until then) |
  | `NEXT_PUBLIC_USE_FIREBASE_EMULATORS` | | | | **never set on Vercel** |

  Since 25 November the sites use the online test server at its own addresses. When a server gets the domains above, change the
  two addresses here and redeploy the three projects.
- **For a server of its own with these domains**, run `deploy.sh` with `WEB_URL=https://yummy247.com`,
  `PARTNER_URL=https://partner.yummy247.com`, `ADMIN_URL=https://admin.yummy247.com`,
  `API_URL=https://api.yummy247.com` and `AGENTS_URL=https://assistant.yummy247.com`. CORS, the payment
  return page (`https://yummy247.com/checkout/callback`) and `PUBLIC_WEB_URL` then use the real addresses. The
  script also deploys the Cloud Run copies of the websites, which are not needed while Vercel serves them. In
  Firebase, add `yummy247.com`, `www.yummy247.com`, `partner.yummy247.com` and `admin.yummy247.com` to
  Authentication → Settings → Authorized domains, to the reCAPTCHA Enterprise key and to the Maps browser key's
  referrers. Then set the variables above to the new project and redeploy the three projects.

## 5b. Domain and email: Namecheap DNS and Zoho Mail (live)

`yummy247.com` is registered at Namecheap, with Namecheap BasicDNS (nameservers `dns1/dns2.registrar-servers.com`).
Records are in Namecheap → Domain List → yummy247.com → Advanced DNS. The values come from the Vercel and Zoho
consoles: copy them from there again if anything is re-created.

| Type | Host | Value | For |
|---|---|---|---|
| A | `@` | `216.198.79.1` | customer website (Vercel) |
| CNAME | `www` | `26564e387b6053cf.vercel-dns-017.com.` | redirect to yummy247.com (Vercel) |
| CNAME | `partner` | `733ebc0d40410c82.vercel-dns-017.com.` | partner dashboard (Vercel) |
| CNAME | `admin` | `d6db04535776b80d.vercel-dns-017.com.` | Command Centre (Vercel) |
| MX | `@` | `mx.zoho.com` (10), `mx2.zoho.com` (20), `mx3.zoho.com` (50) | Zoho Mail |
| TXT | `@` | `v=spf1 include:zohomail.com ~all` | SPF |
| TXT | `zmail._domainkey` | `v=DKIM1; k=rsa; p=…` (Zoho → Domains → yummy247.com → DKIM) | DKIM |
| TXT | `_dmarc` | `v=DMARC1; p=none; rua=mailto:customercare@yummy247.com` | DMARC, report only |
| TXT | `@` | `zoho-verification=zb95984097.zmverify.zoho.com` | Zoho domain ownership |

- **Removed** on 2026-11-20: Namecheap's parking records (`www` → `parkingpage.namecheap.com`, and a URL redirect
  on `@`). Mail Settings were switched from Email Forwarding to **Custom MX**, which also removed Namecheap's
  forwarding SPF record. A domain may have only one SPF record: add any new sender, such as a newsletter tool, to
  the same record (`include:`).
- **Zoho Mail**: the Forever Free plan (up to 5 users, 5 GB each, the web and the Zoho Mail phone app only, no
  IMAP, POP or SMTP; Mail Lite is about $1 per user per month and adds them). It is in Zoho's US data centre
  (zoho.com), organisation "Yummy247". The super admin is `customercare@yummy247.com`: read it at
  https://mail.zoho.com and manage it at https://mailadmin.zoho.com. Zoho verified the domain, MX, SPF and DKIM on
  2026-11-20.
- **DMARC** only reports (`p=none`). Daily reports from the big mail providers arrive at customercare@ as zip or
  xml attachments, and they can be filtered away. After a few weeks of clean reports, change the policy to
  `p=quarantine`.
- **Check** from any computer:
  `nslookup -type=mx yummy247.com 8.8.8.8`, `nslookup -type=txt zmail._domainkey.yummy247.com 8.8.8.8`, and
  Vercel → Project → Settings → Domains ("Valid Configuration").

## 6. Mobile releases

Everything Google Play needs, in order, with the answers for its forms: [PLAY_STORE.md](PLAY_STORE.md).

```bash
flutter build appbundle --release --dart-define=API_URL=https://<api> --dart-define=AGENTS_URL=https://<agents> --dart-define=USE_FIREBASE_EMULATORS=false --dart-define=FIREBASE_API_KEY=<key> --dart-define=FIREBASE_APP_ID=<id> --dart-define=FIREBASE_PROJECT_ID=<project> --dart-define=FIREBASE_SENDER_ID=<sender>
```

`node scripts/build-play-bundle.mjs --server production --build-number N` builds both signed bundles for customers into
`mobile/dist/play` (every Play upload needs a higher N). It reads the git-ignored `.env.production-apps`: the same names
as `.env.online` (API and Yummy addresses, the Firebase app settings, the Maps Android key), with the production
project's values. It refuses to build while that server does not answer, still has the invented demo shops
(`demo_shops` in `/v1/config/public`) or has no real payment provider. `--server test` builds the same bundles for the
online test server, for Play's internal testing only: their names end in `-TEST-SERVER`. Each app's upload key lives outside the repository in
`C:/Users/HP/yummy-chops-play-keys` (`<app>-upload.jks` and `<app>-key.properties`; keep a backup), and Gradle reads it
through the `UPLOAD_KEY_PROPERTIES` environment variable, so the tester APKs keep the debug signature. Play App Signing
re-signs the apps: after the first upload, add Play's app-signing SHA-1 (Play Console → Test and release → App
integrity) to both Firebase Android apps and to the Maps Android key, or Google sign-in and maps fail in Play installs.
If the Firebase key of the Android apps is restricted, allow Play's SHA-1 there too, and the FCM Registration API and the
Firebase Installations API: without them the apps get no notifications ([ADR-0037](adr/0037-phone-notices.md)).

**No notification came?** The API's log says where it stopped:

```bash
gcloud logging read "resource.labels.service_name=gudmeal-api AND jsonPayload.logger=gudmeal_api.services.notices" \
  --project <project> --freshness 1d --limit 20 \
  --format "table(timestamp.date(tz=LOCAL), jsonPayload.message, jsonPayload.phones, jsonPayload.reached, jsonPayload.failed, jsonPayload.reason)"
```

- "notice sent" has the number of phones and how many Google reached; `failed` says why not.
- "phone cannot be told" is a phone that Google gave no address, with the reason. Google's library often says only "FCM
  Registration failed!": then the traffic of the FCM Registration API in the Google Cloud console shows whether the phone
  got as far as Google, and what Google answered.
- Only "notification": nobody is signed in with that account on a phone, or notifications are off there.

Requires an upload keystore (`android/key.properties` or `UPLOAD_KEY_PROPERTIES`, never committed) and Play Console setup; iOS needs an
Apple Developer account, signing certificates and App Store Connect.

**App Check in the apps.** The bundles for Google Play are built with `--dart-define=APP_CHECK=play`: the app asks Play
Integrity for a proof that it is ours and sends it with every request (`X-Firebase-AppCheck`). It works only for apps that
Google Play installed, after both Android apps are registered in the Firebase console (App Check → Apps → Play Integrity,
with the SHA-256 of Play's app signing key) and the Google Cloud project is linked in Play Console (App integrity).
Test builds send no proof, and the test server asks for none. To try the production server with another build, use
`APP_CHECK=debug` and enter the debug token that the phone writes to its log under App Check → Manage debug tokens. Not
tried with Google Play yet.

## 7. Rollback

`gcloud run services update-traffic <service> --to-revisions=<previous>=100` for any of the five services
(`gudmeal-api`, `gudmeal-agents`, `gudmeal-web`, `gudmeal-partner`, `gudmeal-admin`). Database migrations are
forward-only in production; ship a new migration to revert schema changes.

Back to an API from before migration 0007 (ADR-0038): that version does not know refunds that wait for the customer's bank
details. After moving the traffic, run `UPDATE refund_records SET status = 'processing' WHERE status = 'needs_attention'`
on the database; finance can settle them there as before.

Back to an API from before migration 0008 (ADR-0041): it does not know refunds of payments without an order, nor refunds
that were called off. After moving the traffic, run on the database:

```sql
UPDATE refund_records SET order_id = 'payment:' || payment_id WHERE order_id IS NULL;
UPDATE refund_records SET status = 'rejected' WHERE status = 'called_off';
```

Leave the migration, the Firestore indexes and the jobs as they are: the old version does not mind the new columns, and
the job it does not have (`daily-check`) only writes a 404 to the log. Orders, requests, notices and ratings that the new
version wrote are read by the one before it; what it does not know (a sold-out question, a shop's count) stands still until
the new version is back. A shop, dish, option or customer profile that somebody **changes** in the old version loses the fields
that version does not know (a count of what is left, a pause until a time, favourite shops): go back for hours, not for weeks.
An order that our team gave to a rider whose place nobody knew finds no other rider by itself in the old version, when that
rider gives it back: give it to the next one by hand.
Deploy the Command Centre of the same version together with the API.

## 8. The online test server (`yummy-chops-dev`, ADR-0026)

For testers anywhere, without the owner's computer: the API and Yummy on Cloud Run, real Firebase sign-in (anyone can
sign up), Paystack test mode and the invented demo shops. **Running since 25 Nov 2026** (the steps below were done
then); the three yummy247.com websites use it at Cloud Run's addresses (`gudmeal-api-347413934838.europe-west1.run.app`,
`gudmeal-agents-…`). Last redeployed on 26 Dec 2026: the API and Yummy at `524e31d` (everything paid in the app, one ID card for
riders), the database at migration 0007. Testers' apps: https://yummy-chops-dev.web.app.

**The order of a release**:

1. Open a pull request (CI runs the database migrations and the PostgreSQL tests only for pull requests and `main`).
2. `infra/scripts/firestore-indexes.sh yummy-chops-dev`, when `firebase/firestore.indexes.json` changed. It waits.
3. The migration (`alembic upgrade head`), when `services/api/migrations` changed.
4. The API and Yummy, then `infra/scripts/jobs.sh yummy-chops-dev europe-west1`.
5. Merge to `main`, which publishes the websites: **right after the API**, above all the Command Centre. An older one
   asks the new API for steps it no longer has (in between, a rider is taken off an order by giving it to another rider).
6. The testers' apps. An app or website that is newer than the server offers things the server refuses. The other way round the
   customer app from before the reliable-orders version has one gap: an order with a promo code, or with the gift for a friend's
   invitation, needs a phone number now, and that app has no field for one when the customer collects the order. It shows the reason;
   the new app asks for the number.

**Redeploying after a code change** (no new settings): build the images from committed code only, so no local `.env`
is uploaded, then swap the image, which keeps every setting and secret (`deploy.sh` would replace them all):

```bash
git archive HEAD services/api services/agents | tar -x -C <empty folder>
gcloud builds submit <folder>/services/api --tag europe-west1-docker.pkg.dev/yummy-chops-dev/gudmeal/api:<sha> --project yummy-chops-dev --region europe-west1
gcloud run services update gudmeal-api --image europe-west1-docker.pkg.dev/yummy-chops-dev/gudmeal/api:<sha> --project yummy-chops-dev --region europe-west1
```

(the same for `services/agents`, the image `gudmeal/agents` and the service `gudmeal-agents`; the indexes and `alembic upgrade head`
come first, as above: that is the job `gudmeal-migrate` with the new image). To look at a version before people get it, add
`--no-traffic --tag next`, compare the answers at the `next---…` address, then `gcloud run services update-traffic <service>
--to-latest` and `--remove-tags next`. The API needs
`--timeout 300` once (since 2026-12-26: the nightly check asks the payment provider for a whole day), and
`--update-env-vars PUBLIC_PARTNER_URL=https://partner.yummy247.com` once with the reliable-orders version: without it a business
that was approved is told to sign in at `http://localhost:3001`. Roll back
with `gcloud run services update-traffic <service> --to-revisions <previous revision>=100` (section 7 says what else
belongs to it).

The release that took out the wallet and pay on delivery (ADR-0038) went online on 26 December 2026; nothing had been begun in cash.

The apps get their notifications through two Google services that also have to be on in the project (they are, seen on
25 December): `gcloud services list --enabled --project yummy-chops-dev` shows `fcmregistrations.googleapis.com` and
`firebaseinstallations.googleapis.com`, and an API restriction on the Android key has to allow both.

The database (`gudmeal-sql`, db-f1-micro, one zone) restarted for Google's maintenance three times in December
(6, 7 and 15 Dec); each time the jobs that run every minute failed for a minute or two and then carried on. Production needs a standby
(regional) instance and a maintenance window at a quiet hour.

Connections to the database: each running copy of the API opens at most 15, each copy of Yummy at most 19
(`CHECKPOINT_POOL_MAX_SIZE` is 4 of them). With the 20 copies of each that `deploy.sh` allows in production that would be
680, and a db-custom-2-7680 takes 400 unless told otherwise (the test database 25). Before the platform grows that large,
raise the database flag `max_connections` (the database can restart for it), take a larger machine, or allow fewer copies.

The first set-up, as it was done:

1. `gcloud billing projects link yummy-chops-dev --billing-account <id>` and a US$20 budget alert.
2. The bootstrap steps of section 1 with `--project yummy-chops-dev` on each command (do not change the default
   gcloud project; the owner has other projects), but Cloud SQL as **db-f1-micro** (`--tier db-f1-micro
   --availability-type ZONAL`), databases `gudmeal` and `gudmeal_agents`, users with generated passwords, and the
   secrets `api-database-url`, `agents-database-url`, `agents-checkpoint-url`, `api-code-pepper`,
   `channel-token-secret`, plus `paystack-secret-key` from `.env.paystack` (then delete that file).
3. Firestore rules and indexes (section 2).
4. Images with Cloud Build (`gudmeal-api`, `gudmeal-agents`), `alembic upgrade head` as a Cloud Run job, then
   `WEB_URL=https://yummy247.com PARTNER_URL=https://partner.yummy247.com ADMIN_URL=https://admin.yummy247.com
   DEPLOY_WEBSITES=false infra/scripts/deploy.sh development yummy-chops-dev europe-west1 gudmeal <tag>`.
5. Section 4's invoker, Pub/Sub push and Scheduler jobs (`jobs.sh` now), plus `demo-shops` every minute
   (`/internal/jobs/demo-shops`); run `/internal/jobs/seed-demo` once (a one-off Scheduler job, `gcloud scheduler
   jobs run`). Paystack test webhook: `https://<api-url>/v1/webhooks/paystack`.
6. `services/api/.venv/Scripts/python services/api/scripts/online_accounts.py yummy-chops-dev` (staff logins).
7. Google Maps ([GOOGLE_MAPS.md](GOOGLE_MAPS.md); free monthly limits cover testing): enable Maps SDK for Android,
   Maps JavaScript API, Places API (New), Geocoding and Routes, then three keys: a server key in Secret Manager
   `google-maps-server-key` (exact addresses for search and GPS), an Android key restricted to the two apps' package
   names and SHA-1 as `MAPS_ANDROID_KEY` in `.env.online` ("Choose on the map" in the apps), and a browser key for the
   yummy247.com domains as `NEXT_PUBLIC_GOOGLE_MAPS_BROWSER_KEY` on Vercel (the website's map).
8. `node scripts/build-online-apk.mjs`, then `node scripts/build-online-apk.mjs --publish`: testers download from
   https://yummy-chops-dev.web.app.

Sign-in on the test server: Email/Password and Google are on (Firebase console); the tester apps' signing key
(the debug keystore, SHA-1 `0E:0C:D9:…:67:F3`) is registered for both Android apps, which Google sign-in needs.
