# Settings (environment variables)

Every setting of the platform, what it is for and where its value comes from. A test compares this page with the code
(`services/api/tests/unit/test_environment_page.py`): a setting that is missing here, or whose default changed, fails it.

**This repository is public.** No value of a secret belongs into it, into an example file or into this page. Limits the
team changes itself (prices, minutes, how many jobs a day …) are no settings: they are in the Command Centre under
Configuration.

| Where | How a value gets there |
|---|---|
| Your computer | `services/api/.env`, `services/agents/.env`, `apps/*/.env.local` (copy the `.env.example` next to it; git ignores the copy). `scripts/dev.mjs` gives safe values for everything that is needed |
| API and Yummy online | `infra/scripts/deploy.sh`: plain settings directly, secrets from Google's Secret Manager ([DEPLOYMENT.md](DEPLOYMENT.md), sections 1 to 4) |
| Websites | Vercel → Project → Settings → Environment Variables ([DEPLOYMENT.md](DEPLOYMENT.md), section 5a). They are built into the pages, so everybody can read them |
| Phone apps | given when the app is built (`--dart-define`), by the scripts in `scripts/` from a git-ignored file. Everybody who has the app can read them |

The API and Yummy refuse to start online with unsafe settings, and say which one it is (`validate_for_environment` in both
`config.py` files).

In the tables: **secret** means that the value never goes into a file of this repository, a chat or a log. "default" under
*Online* means that nothing has to be set.

## 1. The API (`services/api`)

### The service itself

| Setting | What it is for | Default | Online |
|---|---|---|---|
| `ENVIRONMENT` | `local`, `test`, `development` (the online test server), `staging` or `production`. Online ones refuse unsafe settings, the last two refuse everything meant for tests | `local` | `deploy.sh` |
| `LOG_LEVEL` | How much is written to the log: `DEBUG`, `INFO`, `WARNING` | `INFO` | default |
| `PUBLIC_BASE_URL` | The API's own address, for links to it | `http://localhost:8000` | `deploy.sh` |
| `CORS_ORIGINS` | Addresses of the websites whose pages may ask the API, as a JSON list | the websites on this computer | `deploy.sh` |
| `TRUSTED_PROXY_HOPS` | How many of our own proxies stand in front and pass on the caller's address: 1 on Cloud Run, 2 with a load balancer as well, 0 without | `1` | default |
| `MAX_REQUEST_BYTES` | The largest request that is accepted (photos come in requests) | `8388608` | default |

### Data and files

| Setting | What it is for | Default | Online |
|---|---|---|---|
| `DATA_BACKEND` | `memory` (forgets everything at the end, for tests and the local stack) or `firestore` | `memory` | `deploy.sh`: `firestore` |
| `SEED_DEMO_DATA` | Start with the invented shops. Refused in staging and production | `true` | `deploy.sh`: only on the test server |
| `GCP_PROJECT_ID` | The Google Cloud project with the database, the events and the tasks | `demo-gudmeal` | `deploy.sh` |
| `DATABASE_URL` | **Secret.** Money, refunds and the audit log: SQLite on a computer, PostgreSQL online | `sqlite+aiosqlite:///./gudmeal_local.db` | secret `api-database-url` |
| `DATABASE_ECHO` | Write every SQL statement to the log. Only for looking for an error on a computer | `false` | default |
| `FILE_STORE` | Where photos are kept (ID cards, requests, deliveries): `memory`, `local` or `gcs` | `local` | `deploy.sh`: `gcs` |
| `UPLOADS_DIR` | The folder for `FILE_STORE=local`; git ignores it | `.uploads` | not used |
| `STORAGE_BUCKET` | The bucket for `FILE_STORE=gcs` | none | `deploy.sh`: the project's own |

### Who may ask

| Setting | What it is for | Default | Online |
|---|---|---|---|
| `FIREBASE_PROJECT_ID` | The Firebase project whose sign-ins count | `demo-gudmeal` | `deploy.sh` |
| `APP_CHECK_ENFORCED` | Answer only our own websites and apps (Firebase App Check). Must be on in production | `false` | `deploy.sh`: on in production |
| `CHECK_TOKEN_REVOCATION` | Ask Firebase whether a sign-in was ended meanwhile | `true` | default |
| `TRUSTED_SERVICE_ACCOUNTS` | Our own services that may ask without App Check (Yummy), as a JSON list | none | `deploy.sh` |
| `INTERNAL_AUTH_MODE` | How timers and events prove themselves on `/internal/*`: `shared_secret` or `oidc` (a token signed by Google) | `shared_secret` | `deploy.sh`: `oidc` |
| `INTERNAL_SHARED_SECRET` | **Secret.** For `shared_secret`, sent as `X-Internal-Token` | none | not used |
| `INTERNAL_OIDC_AUDIENCE` | For `oidc`: the address the token must be made for | none | `deploy.sh` |
| `INTERNAL_OIDC_SERVICE_ACCOUNTS` | For `oidc`: who may call, as a JSON list | none | `deploy.sh` |
| `CODE_PEPPER` | **Secret.** The key of the marks by which a block knows a customer's number and e-mail address (ADR-0042). 32 characters or more. With another value older blocks no longer know the numbers, only the accounts | a placeholder for this computer | secret `api-code-pepper` |

`FIREBASE_AUTH_EMULATOR_HOST`, `FIRESTORE_EMULATOR_HOST`, `FIREBASE_STORAGE_EMULATOR_HOST` and `STORAGE_EMULATOR_HOST` send
Google's libraries to pretend services on this computer. An API online does not start when one of them is set: they accept
sign-ins that nobody signed.

### Payments

| Setting | What it is for | Default | Online |
|---|---|---|---|
| `PAYMENT_DEFAULT_PROVIDER` | `paystack` or `flutterwave` | `paystack` | default |
| `PAYMENT_FAILOVER_PROVIDER` | Tried when the first one cannot start a payment, and only if it has a key | `flutterwave` | default |
| `PAYMENT_CALLBACK_URL` | The page people come back to after paying | `http://localhost:3000/checkout/callback` | `deploy.sh` |
| `PAYSTACK_SECRET_KEY` | **Secret.** `sk_test_…` everywhere except in production, where only `sk_live_…` is accepted. The owner puts the live key into Secret Manager themselves | none | secret `paystack-secret-key` |
| `PAYSTACK_BASE_URL` | Paystack's address | `https://api.paystack.co` | default |
| `PAYSTACK_WEBHOOK_IP_ALLOWLIST` | Take Paystack's messages only from these addresses, as a JSON list. The signature is checked in any case | none | optional |
| `FLUTTERWAVE_SECRET_KEY` | **Secret.** Only with Flutterwave | none | not set up |
| `FLUTTERWAVE_SECRET_HASH` | **Secret.** What Flutterwave's messages prove themselves with | none | not set up |
| `FLUTTERWAVE_BASE_URL` | Flutterwave's address | `https://api.flutterwave.com/v3` | default |
| `PAYMENT_HTTP_TIMEOUT_SECONDS` | How long an answer of the payment provider is waited for | `15` | default |
| `CUSTOMER_EMAIL_FALLBACK_DOMAIN` | Providers want an e-mail address with every payment. A customer without one gets an address of this domain there | `customers.yummy247.com` | default |
| `REFUND_AUTO_APPROVE_LIMIT_KOBO` | Refunds up to this amount go out without a person's yes. 0: every refund needs one (refunds that the rules give back at once, for orders called off before the food was made, are not meant) | `0` | default |
| `SPLIT_EXPOSURE_LIMIT_KOBO` | The most unfinished money of one shop that may already be at its bank ([ADR-0028](adr/0028-business-branches-and-split-payments.md)); above it, or while the shop owes money back, it is paid with the weekly settlement | `20000000` | default |

### Events and timers

| Setting | What it is for | Default | Online |
|---|---|---|---|
| `EVENT_BUS` | `inprocess` or `pubsub` | `inprocess` | `deploy.sh`: `pubsub` |
| `PUBSUB_TOPIC` | The topic for `pubsub` | `gudmeal-domain-events` | default |
| `TASK_QUEUE` | `inprocess` or `cloudtasks` | `inprocess` | `deploy.sh`: `cloudtasks` |
| `CLOUD_TASKS_LOCATION` | The region of the queue | `europe-west1` | `deploy.sh` |
| `CLOUD_TASKS_QUEUE` | The name of the queue | `gudmeal-default` | default |
| `CLOUD_TASKS_SERVICE_ACCOUNT` | Who the timers call as | none | `deploy.sh` |

### Orders and deliveries

The Command Centre's own limits come first; these are what counts until somebody changes them there.

| Setting | What it is for | Default | Online |
|---|---|---|---|
| `QUOTE_TTL_SECONDS` | How long a price at checkout stays good | `600` | default |
| `UNPAID_ORDER_TTL_SECONDS` | After this an order that nobody paid is called off | `1800` | default |
| `RESTAURANT_ACCEPT_TIMEOUT_SECONDS` | How long a shop has to accept an order | `480` | default |
| `DISPATCH_OFFER_TIMEOUT_SECONDS` | How long a rider has to take a job | `45` | default |
| `DISPATCH_CALL_LEAD_MINUTES` | A rider is called this long before the food is ready. 999: as soon as the shop accepts | `15` | default |
| `DISPATCH_PICKUP_RADIUS_KM` | How far around the shop riders are asked first; it widens by 3 km each round | `6` | default |
| `DISPATCH_REOFFER_SECONDS` | A rider who missed a job is asked again after this long | `300` | default |
| `DELIVERY_CODE_MAX_ATTEMPTS` | Wrong codes for one order before no more are taken; then only our team can say that it was delivered, and writes down how they know | `5` | default |

### Reaching people

Each way next to the apps' own notices needs a contract with its provider and stays off until all its settings are there
([DEPLOYMENT.md](DEPLOYMENT.md), section 4b). None of them has been tried with a real account yet.

| Setting | What it is for | Default | Online |
|---|---|---|---|
| `NOTIFIER` | `log` (write notices to the log) or `fcm` (send them to the phones) | `log` | `deploy.sh`: `fcm` |
| `SMS_PROVIDER` | `none` or `termii` | `none` | `deploy.sh`, with the next ones |
| `TERMII_BASE_URL` | Termii gives every account its own address | none | for `deploy.sh` |
| `TERMII_API_KEY` | **Secret.** Termii's key for our account | none | secret `termii-api-key` |
| `SMS_SENDER_ID` | The name people see, 3 to 11 letters, approved by Termii | none | for `deploy.sh` |
| `SMTP_HOST` | The mail server; without it no e-mail goes out | none | for `deploy.sh` |
| `SMTP_PORT` | 587 with STARTTLS, 465 encrypted from the start | `587` | for `deploy.sh` |
| `SMTP_USERNAME` | The account at the mail server | none | for `deploy.sh` |
| `SMTP_PASSWORD` | **Secret.** Its password | none | secret `smtp-password` |
| `EMAIL_FROM` | Who the e-mail is from: `Yummy Chops <orders@yummy247.com>` | none | for `deploy.sh` |
| `WHATSAPP_NOTICE_TEMPLATE` | The name of a message template that Meta approved, with two gaps | none | for `deploy.sh` |
| `WHATSAPP_NOTICE_LANGUAGE` | The template's language | `en` | for `deploy.sh` |
| `CALL_MASKING_NUMBER` | The number customers and riders call instead of each other's own | none | for `deploy.sh` |
| `CALL_MASKING_SECRET` | **Secret.** What the phone provider proves itself with (`X-Call-Token`), 32 characters or more | none | secret `call-masking-secret` |
| `SUPPORT_PHONE` | Our customer care's phone number. Empty: the apps say "coming soon" | none | for `deploy.sh` |
| `SUPPORT_WHATSAPP` | The same for WhatsApp | none | for `deploy.sh` |
| `SUPPORT_EMAIL` | The mailbox of customer care | `customercare@yummy247.com` | default |
| `SUPPORT_HOURS` | When somebody answers | `Every day, 8am to 10pm` | for `deploy.sh`, optional |

### Maps

[GOOGLE_MAPS.md](GOOGLE_MAPS.md) says how to make the keys and what they cost.

| Setting | What it is for | Default | Online |
|---|---|---|---|
| `GOOGLE_MAPS_API_KEY` | **Secret.** Addresses and routes. Without it the API uses its own table of areas and says that times are estimates | none | secret `google-maps-server-key` |
| `MAPS_ROUTES_ENABLED` | Ask Google for routes at all | `true` | default |
| `MAPS_TRAVEL_MODE` | `DRIVE` or `TWO_WHEELER` | `DRIVE` | default |
| `MAPS_TRAFFIC_AWARE` | Count the traffic: better times at Google's higher price | `true` | default |
| `MAPS_LIVE_ETA_REFRESH_SECONDS` | How often the arrival of one delivery is measured again at most | `180` | default |
| `MAPS_TIMEOUT_SECONDS` | How long an answer of Google is waited for | `4` | default |
| `MAPS_DAILY_REQUEST_CAP` | The most questions to Google a day, for each running copy of the API | `20000` | default |

### Yummy on WhatsApp

Off until the owner approves Meta's costs ([DEPLOYMENT.md](DEPLOYMENT.md), section 4a).

| Setting | What it is for | Default | Online |
|---|---|---|---|
| `WHATSAPP_ENABLED` | The whole channel | `false` | `deploy.sh` |
| `WHATSAPP_PROVIDER` | `sandbox` (only writes to the log) or `cloud` (Meta) | `sandbox` | `deploy.sh` |
| `WHATSAPP_ACCESS_TOKEN` | **Secret.** The permanent token of the system user | none | secret `whatsapp-access-token` |
| `WHATSAPP_APP_SECRET` | **Secret.** What Meta signs its messages with | none | secret `whatsapp-app-secret` |
| `WHATSAPP_VERIFY_TOKEN` | **Secret.** Chosen by us, entered at Meta | none | secret `whatsapp-verify-token` |
| `WHATSAPP_PHONE_NUMBER_ID` | Meta's id of our number | none | for `deploy.sh` |
| `WHATSAPP_BUSINESS_NUMBER` | The number customers write to | none | for `deploy.sh` |
| `WHATSAPP_GRAPH_VERSION` | The version of Meta's API | `v21.0` | default |
| `CHANNEL_TOKEN_SECRET` | **Secret.** The API and Yummy share it: it proves for whom a chat on WhatsApp speaks. 32 characters or more | a placeholder for this computer | secret `channel-token-secret` |
| `AGENTS_BASE_URL` | Yummy's address | `http://localhost:8100` | `deploy.sh` |
| `PUBLIC_WEB_URL` | The customer website, for links in messages | `http://localhost:3000` | `deploy.sh` |
| `PUBLIC_PARTNER_URL` | The shops' website, for links in e-mails that answer a shop | `http://localhost:3001` | `deploy.sh` |

### For tests only

Staging and production refuse the first two; no server online starts with the third.

| Setting | What it is for | Default | Online |
|---|---|---|---|
| `DEMO_SHOPS_ALWAYS_OPEN` | The invented shops take orders at any hour | `false` | `deploy.sh`: only on the test server |
| `DEMO_SHOP_AUTOPILOT` | The invented shops accept and pack orders by themselves | `false` | `deploy.sh`: only on the test server |
| `SANDBOX_FOLLOWS_LAN_ADDRESS` | The pretend payment page opens at the address this computer has on its Wi-Fi right now. `LAN_IP` gives the address by hand | `false` | never |

## 2. Yummy, the assistant (`services/agents`)

| Setting | What it is for | Default | Online |
|---|---|---|---|
| `ENVIRONMENT` | As for the API | `local` | `deploy.sh` |
| `LOG_LEVEL` | As for the API | `INFO` | default |
| `CORS_ORIGINS` | As for the API | the websites on this computer | `deploy.sh` |
| `API_BASE_URL` | The API's address: Yummy does everything through it, as the person who is chatting | `http://localhost:8000` | `deploy.sh` |
| `API_TIMEOUT_SECONDS` | How long an answer of the API is waited for | `15` | default |
| `INTERNAL_AUTH_MODE` | How Yummy proves to the API that a call comes from it: `none`, `shared_secret` or `oidc` | `none` | `deploy.sh`: `oidc` |
| `INTERNAL_SHARED_SECRET` | **Secret.** For `shared_secret`, the same as the API's | none | not used |
| `API_OIDC_AUDIENCE` | For `oidc`: the address the token is made for. Empty: `API_BASE_URL` | none | default |
| `CHANNEL_TOKEN_SECRET` | **Secret.** The same as the API's | a placeholder for this computer | secret `channel-token-secret` |
| `FIREBASE_PROJECT_ID` | As for the API | `demo-gudmeal` | `deploy.sh` |
| `CHECK_TOKEN_REVOCATION` | As for the API. Must be on in staging and production | `false` | `deploy.sh`: on |
| `APP_CHECK_ENFORCED` | As for the API | `false` | `deploy.sh`: on in production |
| `LLM_BACKEND` | Where Gemini runs: `vertex` (billed to the Google Cloud project, no key) or `ai_studio` (a key, for trying things out) | `ai_studio` | `deploy.sh`: `vertex` |
| `VERTEX_PROJECT` | The project for `vertex` | none | `deploy.sh` |
| `VERTEX_LOCATION` | The region for `vertex` | `global` | default |
| `GOOGLE_API_KEY` | **Secret.** Only for `ai_studio`. Without a model Yummy answers in its rule-based mode | none | not used |
| `GEMINI_MODEL` | The model. Staging and production need a fixed version, no "latest" (`services/agents/scripts/check_gemini_models.py` lists them) | `gemini-flash-latest` | secret `gemini-model` |
| `GEMINI_FALLBACK_MODEL` | Tried when the first model does not answer | none | optional |
| `LLM_TEMPERATURE` | How freely Yummy words its answers | `0.2` | default |
| `LLM_TIMEOUT_SECONDS` | How long an answer of the model is waited for | `30` | default |
| `LLM_MAX_RETRIES` | How often a failed question to the model is asked again | `2` | default |
| `LLM_MAX_OUTPUT_TOKENS` | The longest answer of one question to the model, its thinking included | `8192` | default |
| `PRICE_INPUT_PER_MILLION_USD` | The model's price for reading, to count what Yummy costs. Take it from Google's price list | `0.3` | default |
| `PRICE_OUTPUT_PER_MILLION_USD` | The same for writing | `2.5` | default |
| `USER_DAILY_TOKEN_BUDGET` | What one account may use a day (Lagos time); then the rule-based mode answers. 0: no limit | `500000` | default |
| `GLOBAL_DAILY_COST_BUDGET_USD` | What everybody together may cost a day; then the rule-based mode answers. 0: no limit | `10` | default |
| `CHECKPOINTER` | Where running chats are kept: `memory`, `sqlite` or `postgres` | `sqlite` | `deploy.sh`: `postgres` |
| `CHECKPOINT_SQLITE_PATH` | The file for `sqlite` | `./agents_checkpoints.sqlite` | not used |
| `CHECKPOINT_POSTGRES_URL` | **Secret.** For `postgres` | none | secret `agents-checkpoint-url` |
| `CHECKPOINT_POOL_MAX_SIZE` | The most connections to it, for each running copy of Yummy | `4` | default |
| `DATABASE_URL` | **Secret.** Chats, what was done, and what it cost | `sqlite+aiosqlite:///./gudmeal_agents.db` | secret `agents-database-url` |
| `MAX_MESSAGE_CHARS` | The longest message a person may write | `2000` | default |
| `MAX_GRAPH_STEPS` | The most steps Yummy takes for one message | `12` | default |
| `CHAT_RATE_PER_MINUTE` | The most messages of one person a minute | `12` | default |
| `HISTORY_MESSAGES` | How many earlier messages the model sees | `30` | default |
| `MAX_TOOL_OUTPUT_CHARS` | The longest result of one look-up that is shown to the model | `16000` | default |

`LANGSMITH_TRACING`, `LANGSMITH_API_KEY` (a secret) and `LANGSMITH_PROJECT` are read by the library: a record of every
step for looking for errors. It is off online, because chats would leave our systems.

## 3. The websites (`apps/web`, `apps/partner`, `apps/admin`)

Everything called `NEXT_PUBLIC_…` can be read by every visitor: never put a secret there.

| Setting | What it is for | Sites |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | The API's address | all |
| `API_URL` | The same for pages that the server makes | web |
| `NEXT_PUBLIC_AGENTS_URL` | Yummy's address | web, admin |
| `NEXT_PUBLIC_SITE_URL` | The site's own address, for links and search engines | web |
| `NEXT_PUBLIC_FIREBASE_API_KEY`, `NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN`, `NEXT_PUBLIC_FIREBASE_PROJECT_ID`, `NEXT_PUBLIC_FIREBASE_APP_ID` | The Firebase web app that signs people in (public by design) | all |
| `NEXT_PUBLIC_USE_FIREBASE_EMULATORS` | `true` only on this computer. Never on Vercel | all |
| `NEXT_PUBLIC_APP_CHECK_SITE_KEY` | The reCAPTCHA Enterprise key for App Check. Production needs it | all |
| `NEXT_PUBLIC_GOOGLE_MAPS_BROWSER_KEY` | Map pictures; without it the maps are drawn simply. Restrict it to our addresses | all, optional |
| `NEXT_PUBLIC_FIREBASE_VAPID_KEY` | Notices about new orders in the shop's browser. The owner makes it in the Firebase console; without it the switch is not shown. Not tried with a real key yet | partner, optional |
| `NEXT_PUBLIC_APPLE_SIGN_IN` | `true` shows "Continue with Apple", once an Apple developer account exists | web, optional |
| `BUILD_STANDALONE` | `true` while the images for Cloud Run are built | all |

## 4. The phone apps (`mobile/customer`, `mobile/rider`)

Given with `--dart-define=NAME=value`. `scripts/build-online-apk.mjs`, `scripts/build-play-bundle.mjs` and
`scripts/build-test-apk.mjs` do it.

| Setting | What it is for |
|---|---|
| `API_URL`, `AGENTS_URL` | Where the API and Yummy are. A store build without them refuses to be used |
| `FIREBASE_API_KEY`, `FIREBASE_APP_ID`, `FIREBASE_PROJECT_ID`, `FIREBASE_SENDER_ID` | The Firebase app that signs people in and brings notices (public by design) |
| `GOOGLE_WEB_CLIENT_ID` | For "Continue with Google" |
| `APPLE_SIGN_IN` | `true` shows "Continue with Apple" |
| `APP_CHECK` | How the app proves that it is ours: `play` in the bundles for Google Play, `debug` with a debug token, nothing in test builds |
| `MAPS_ENABLED` | `true` when a key for the maps is built in |
| `MAPS_BROWSER_KEY` | Only for the customer app in a browser |
| `USE_FIREBASE_EMULATORS` | `true` in test builds for the local stack; must be `false` in every other release build |
| `AUTH_EMULATOR_HOST`, `AUTH_EMULATOR_PORT` | Where the sign-in emulator is, when it is not next to the API |
| `FIND_TEST_SERVER`, `TEST_SERVER_HOSTS` | Test builds look for this computer in the phone's Wi-Fi by themselves |
| `RIDER_TEST_LOCATION` | Test builds: where the rider stands, without a real position |

For the Android build itself (environment variables of the computer that builds): `MAPS_API_KEY` is the key for the maps, and
`UPLOAD_KEY_PROPERTIES` names the file with the upload key for Google Play. That file and the key stay outside of the
repository.

## 5. Files on the computer that builds and tests

All git-ignored; only their names are here. The scripts say what is missing in them.

| File | What is in it | Used by |
|---|---|---|
| `.env.online` | The online test server for tester apps: `API_URL`, `AGENTS_URL`, the `FIREBASE_…` values, `CUSTOMER_FIREBASE_APP_ID`, `RIDER_FIREBASE_APP_ID`, `GOOGLE_WEB_CLIENT_ID`, `MAPS_ANDROID_KEY` | `build-online-apk.mjs`, `build-play-bundle.mjs --server test` |
| `.env.production-apps` | The same for the production server, once there is one | `build-play-bundle.mjs --server production` |
| `.env.online-accounts` | **Secret.** Accounts for testers of the online test server | people |
| `.env.paystack` | **Secret.** `PAYSTACK_SECRET_KEY` with a test key ([PAYSTACK_TEST_MODE.md](PAYSTACK_TEST_MODE.md)); a live key is refused | `dev.mjs --paystack` |
| `.env.remote-link` | `REMOTE_LINK_DOMAIN`, and **secret** `REMOTE_TESTER_PASSWORD` ([LOCAL_DEVELOPMENT.md](LOCAL_DEVELOPMENT.md), section 7) | `dev.mjs gateway tunnel` |

For the tests: `TEST_DATABASE_URL` (a PostgreSQL to run the money tests against), `E2E_API_URL`, `E2E_AGENTS_URL` and
`E2E_INTERNAL_SECRET` (the end-to-end check against another address than this computer's), `DEMO_USER_PASSWORD` (the
password of the invented accounts in the sign-in emulator), `REMOTE_GATEWAY_PORT` and `REMOTE_GATEWAY_SESSIONS` (the public
test link), `PLAY_KEYS_DIR` (the folder with the upload keys).

The GitHub settings for releases are in [DEPLOYMENT.md](DEPLOYMENT.md), section 3.
