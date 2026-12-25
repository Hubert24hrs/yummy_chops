#!/usr/bin/env bash
# Puts the Firestore indexes of this version in place and waits until they are built. Firestore refuses a question whose
# index is missing or half built, so this comes BEFORE a new API. Indexes that this version does not use are kept: the
# version before may still need them.
#
#   infra/scripts/firestore-indexes.sh yummy-chops-dev
#
# Needs Node (npx) and gcloud. A new index takes some minutes, longer with a lot of data; WAIT_MINUTES (60) is the limit.
set -euo pipefail

PROJECT="${1:?project id required, e.g. yummy-chops-dev}"
WAIT_MINUTES="${WAIT_MINUTES:-60}"
cd "$(dirname "$0")/../../firebase"
WANTED=$(node -p "require('./firestore.indexes.json').indexes.length")

npx --yes firebase-tools@14 deploy --only firestore:indexes --project "$PROJECT" --non-interactive

for ((waited = 0; ; waited += 15)); do
  STATES=$(gcloud firestore indexes composite list --project "$PROJECT" --database "(default)" --format 'value(state)')
  if grep -q NEEDS_REPAIR <<<"$STATES"; then
    echo "An index could not be built (NEEDS_REPAIR): delete it in the Firestore console and run this again." >&2
    exit 1
  fi
  READY=$(grep -c '^READY$' <<<"$STATES" || true)
  BUILDING=$(grep -c '^CREATING$' <<<"$STATES" || true)
  if ((READY >= WANTED && BUILDING == 0)); then
    echo "All $READY indexes are ready."
    exit 0
  fi
  if ((waited >= WAIT_MINUTES * 60)); then
    echo "After $WAIT_MINUTES minutes $READY of $WANTED indexes are ready. Do not deploy the API before they all are." >&2
    exit 1
  fi
  echo "$READY of $WANTED indexes are ready"
  sleep "${PAUSE:-15}"
done
