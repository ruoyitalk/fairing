#!/usr/bin/env bash
# Run before a release and again before uploading a locally built artifact.
set -euo pipefail
cd "$(dirname "$0")/.."
expected=${1:?expected release commit}

check_checkout() {
  local branch head changes
  branch=$(git symbolic-ref -q HEAD) || branch=
  head=$(git rev-parse --verify HEAD)
  changes=$(git status --porcelain=v1 --untracked-files=normal)
  if [[ "$branch" != refs/heads/main || "$head" != "$expected" || -n "$changes" ]]; then
    echo "Release requires a clean main checkout at $expected." >&2
    exit 1
  fi
}

check_checkout
# The local remote-tracking ref may predate a push from another checkout.
if ! tip=$(GIT_TERMINAL_PROMPT=0 git ls-remote --exit-code --refs origin refs/heads/main); then
  echo "Cannot verify origin/main. Release stopped." >&2
  exit 1
fi
if [[ "$tip" != "$expected"$'\trefs/heads/main' ]]; then
  echo "Release commit $expected is not the current origin/main." >&2
  exit 1
fi
check_checkout
