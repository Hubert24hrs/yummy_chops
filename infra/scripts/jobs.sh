#!/usr/bin/env bash
# What sets the server to work without anybody calling it: Pub/Sub brings it the news of every step (/internal/events),
# and Cloud Scheduler starts its jobs (/internal/jobs/…). Run it after the first deploy of an environment and with every
# release (docs/DEPLOYMENT.md §8, "The order of a release"): what is there is brought up to date, nothing is deleted.
#
#   infra/scripts/jobs.sh yummy-chops-dev europe-west1
#
# With custom domains set API_URL (urls.sh), the same as for deploy.sh.
set -euo pipefail

PROJECT="${1:?project id required, e.g. yummy-chops-dev}"
REGION="${2:-europe-west1}"
TASKS="gudmeal-tasks@$PROJECT.iam.gserviceaccount.com" # the only account that may call /internal/*
source "$(dirname "$0")/urls.sh"

say() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
exists() { "$@" >/dev/null 2>&1; }

say "Who may call the server's jobs"
gcloud run services add-iam-policy-binding gudmeal-api --project "$PROJECT" --region "$REGION" \
  --member "serviceAccount:$TASKS" --role roles/run.invoker >/dev/null

say "Events"
# An event that failed ten times goes to a topic of its own. Without a subscription there it would be gone at once: this
# one keeps it for seven days, so somebody can read what happened and send it again (docs/DEPLOYMENT.md §4c).
exists gcloud pubsub topics describe gudmeal-domain-events-dlq --project "$PROJECT" ||
  gcloud pubsub topics create gudmeal-domain-events-dlq --project "$PROJECT"
exists gcloud pubsub subscriptions describe gudmeal-events-dead --project "$PROJECT" ||
  gcloud pubsub subscriptions create gudmeal-events-dead --project "$PROJECT" --topic gudmeal-domain-events-dlq \
    --message-retention-duration 7d --expiration-period never
# The server has 60 seconds for an event; one that failed comes again after 10 seconds, then less and less often.
PUSH=(--push-endpoint "$API_URL/internal/events" --push-auth-service-account "$TASKS"
  --push-auth-token-audience "$API_URL" --dead-letter-topic gudmeal-domain-events-dlq --max-delivery-attempts 10
  --ack-deadline 60 --min-retry-delay 10s --max-retry-delay 300s)
if exists gcloud pubsub subscriptions describe gudmeal-events-push --project "$PROJECT"; then
  gcloud pubsub subscriptions update gudmeal-events-push --project "$PROJECT" "${PUSH[@]}"
else
  gcloud pubsub subscriptions create gudmeal-events-push --project "$PROJECT" --topic gudmeal-domain-events "${PUSH[@]}"
fi
# Pub/Sub counts the attempts and moves the event with its own identity: it needs a role on both ends.
gcloud beta services identity create --service pubsub.googleapis.com --project "$PROJECT" >/dev/null 2>&1 || true
PUBSUB_AGENT="service-$PROJECT_NUMBER@gcp-sa-pubsub.iam.gserviceaccount.com"
gcloud pubsub topics add-iam-policy-binding gudmeal-domain-events-dlq --project "$PROJECT" \
  --member "serviceAccount:$PUBSUB_AGENT" --role roles/pubsub.publisher >/dev/null
gcloud pubsub subscriptions add-iam-policy-binding gudmeal-events-push --project "$PROJECT" \
  --member "serviceAccount:$PUBSUB_AGENT" --role roles/pubsub.subscriber >/dev/null

say "Jobs"
# name | when, in Nigerian time
JOBS=(
  "relay-outbox|* * * * *"          # news that was saved and not sent on yet
  "sweep|*/5 * * * *"               # orders, refunds and riders that wait for something, and the team's alerts
  "reconcile-payments|*/10 * * * *" # payments whose message never came
  "renew-plus|0 8 * * *"            # reminds Plus members before their membership ends
  "daily-check|0 4 * * *"           # yesterday next to the payment provider's lists; records of shops and riders
)
for job in "${JOBS[@]}"; do
  name="${job%%|*}"
  if exists gcloud scheduler jobs describe "gudmeal-$name" --project "$PROJECT" --location "$REGION"; then
    what=update
  else
    what=create
  fi
  gcloud scheduler jobs "$what" http "gudmeal-$name" --project "$PROJECT" --location "$REGION" \
    --schedule "${job##*|}" --time-zone Africa/Lagos --uri "$API_URL/internal/jobs/$name" --http-method POST \
    --oidc-service-account-email "$TASKS" --oidc-token-audience "$API_URL" --attempt-deadline 300s >/dev/null
  echo "$name: ${job##*|} (${what}d)"
done
