#!/bin/bash
# Sets an account's tier by hand until Stripe billing exists (same idea as
# one-and-done-cloud/scripts/set-tier.sh). Invokes the Lambda directly with
# { kind: 'setTier' }, which looks the account up by email hash and writes
# tier onto its user_account item.
# Usage: backend/scripts/set-tier.sh <email> <paid|free>
set -e
EMAIL=$1
TIER=$2
if [ -z "$EMAIL" ] || [ -z "$TIER" ]; then
  echo "Usage: backend/scripts/set-tier.sh <email> <paid|free>" >&2
  exit 1
fi
OUT=$(mktemp)
aws lambda invoke --function-name calorie-counter-api-prod --cli-binary-format raw-in-base64-out \
  --payload "{\"kind\":\"setTier\",\"email\":\"${EMAIL}\",\"tier\":\"${TIER}\"}" "$OUT" --no-cli-pager
cat "$OUT"
echo
rm -f "$OUT"
