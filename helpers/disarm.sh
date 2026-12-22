#!/usr/bin/env bash
# disarm.sh: turn a pull request's auto-merge off, and fail unless it is off afterwards.
#
#     helpers/disarm.sh <number>
#
# `gh pr merge --disable-auto` fails when auto-merge was not on, so its exit cannot tell "already
# off" from "still on". The state read back can. Needs GH_TOKEN and the repository's checkout.
#
# Name provisional.
set -euo pipefail

number="$1"
gh pr merge "$number" --disable-auto || true
armed="$(gh pr view "$number" --json autoMergeRequest --jq '.autoMergeRequest != null')"
if [ "$armed" != false ]; then
  echo "::error::auto-merge on #$number is not off, or could not be read: ${armed:-nothing}"
  exit 1
fi
