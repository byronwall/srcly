#!/usr/bin/env bash
# The required checks `build` and `browser` in release.yml: pass when `changes`
# passed and every other needed job passed, or, when the PR changes no code
# (CODE=false), when every other needed job was skipped.
# RESULTS is the job's `needs` context as JSON.
set -euo pipefail
echo "$RESULTS" | jq -r 'to_entries[] | "\(.key): \(.value.result)"'
echo "code: $CODE"
test "$(echo "$RESULTS" | jq -r .changes.result)" = success
if [ "$CODE" = true ]; then want=success; else want=skipped; fi
echo "$RESULTS" | jq -e --arg want "$want" 'del(.changes) | all(.[]; .result == $want)' > /dev/null
