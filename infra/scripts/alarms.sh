#!/usr/bin/env bash
# Who hears of it when somebody is needed and the Command Centre is open nowhere: alarms of Google Cloud Monitoring, sent
# to an e-mail address, and to a phone when you like (docs/DEPLOYMENT.md §4c). Run it after the first deploy of an
# environment, and again when something here changes: what is there is brought up to date, nothing is deleted.
#
#   infra/scripts/alarms.sh yummy-chops-dev team@example.com [channel ...]
#
# channel: the id of one that you made in the console, for a phone (SMS, or the Google Cloud app). Those need a code that
# Google sends to the phone, so they can't be made here: Monitoring > Alerting > Edit notification channels.
set -euo pipefail

PROJECT="${1:?project id required, e.g. yummy-chops-dev}"
EMAIL="${2:?the e-mail address that gets the alarms}"
[[ "$EMAIL" == *@*.* && "$EMAIL" != *[\"\\\ ]* ]] || { echo "this is not an e-mail address: $EMAIL" >&2; exit 1; }

say() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }

say "Who is told"
MAIL="$(gcloud beta monitoring channels list --project "$PROJECT" \
  --filter "type=\"email\" AND labels.email_address=\"$EMAIL\"" --format 'value(name)' --limit 1)"
[[ -n "$MAIL" ]] || MAIL="$(gcloud beta monitoring channels create --project "$PROJECT" --type email \
  --display-name "Yummy Chops team" --channel-labels "email_address=$EMAIL" --format 'value(name)')"
CHANNELS="\"$MAIL\""
echo "$EMAIL"
for id in "${@:3}"; do
  CHANNELS+=", \"projects/$PROJECT/notificationChannels/${id##*/}\""
  echo "channel ${id##*/}"
done

# alarm <name> <what to do> <condition, JSON> [more fields of the policy, JSON]
alarm() {
  local policy name did=created
  policy="{\"displayName\": \"$1\", \"combiner\": \"OR\", \"enabled\": true,
    \"documentation\": {\"content\": \"$2\", \"mimeType\": \"text/markdown\"},
    \"conditions\": [{\"displayName\": \"$1\", $3}], \"notificationChannels\": [$CHANNELS]${4:+, $4}}"
  name="$(gcloud monitoring policies list --project "$PROJECT" --filter "displayName=\"$1\"" --format 'value(name)' --limit 1)"
  if [[ -n "$name" ]]; then
    gcloud monitoring policies update "$name" --project "$PROJECT" --policy "$policy" >/dev/null
    did=updated
  else
    gcloud monitoring policies create --project "$PROJECT" --policy "$policy" >/dev/null
  fi
  echo "$1 ($did)"
}
# A line in the log: at most one message every five minutes, closed after half an hour without another one.
line() { printf '"conditionMatchedLog": {"filter": "%s"}' "${1//\"/\\\"}"; }
ONE_IN_FIVE='"alertStrategy": {"notificationRateLimit": {"period": "300s"}, "autoClose": "1800s"}'
API='resource.type="cloud_run_revision" AND resource.labels.service_name="gudmeal-api"'

say "Alarms"
# What the Command Centre shows as urgent: an order, a refund or a rider that nobody has looked after.
alarm "Yummy Chops: somebody is needed now" \
  "An order, a refund or a rider needs somebody, and nobody has looked after it. Open the Command Centre: the alert is on its first page." \
  "$(line "$API AND severity=CRITICAL AND (jsonPayload.message=\"order alert\" OR jsonPayload.message=\"rider emergency\")")" \
  "$ONE_IN_FIVE"
# Without these jobs nothing is noticed any more, so no other alarm would come either.
alarm "Yummy Chops: a job of the server fails" \
  "A job that runs every few minutes, or a part of it, failed. When it keeps failing, orders that are stuck are not noticed any more. The log of gudmeal-api has the reason." \
  "$(line "(resource.type=\"cloud_scheduler_job\" AND severity>=ERROR) OR ($API AND jsonPayload.message=\"job step failed\")")" \
  "$ONE_IN_FIVE"
alarm "Yummy Chops: an event was given up" \
  "News of an order that failed ten times waits in gudmeal-events-dead (docs/DEPLOYMENT.md, section 4c)." \
  '"conditionThreshold": {"filter": "resource.type=\"pubsub_subscription\" AND resource.labels.subscription_id=\"gudmeal-events-dead\" AND metric.type=\"pubsub.googleapis.com/subscription/num_undelivered_messages\"", "comparison": "COMPARISON_GT", "thresholdValue": 0, "duration": "0s", "aggregations": [{"alignmentPeriod": "300s", "perSeriesAligner": "ALIGN_MAX"}]}'
alarm "Yummy Chops: the server answers with errors" \
  "The API or Yummy answered more than ten questions in five minutes with a failure of the server (5xx). The log has the reason; docs/DEPLOYMENT.md says how to go back to the version before." \
  '"conditionThreshold": {"filter": "resource.type=\"cloud_run_revision\" AND metric.type=\"run.googleapis.com/request_count\" AND metric.labels.response_code_class=\"5xx\"", "comparison": "COMPARISON_GT", "thresholdValue": 10, "duration": "0s", "aggregations": [{"alignmentPeriod": "300s", "perSeriesAligner": "ALIGN_DELTA", "crossSeriesReducer": "REDUCE_SUM", "groupByFields": ["resource.labels.service_name"]}]}'
