#!/bin/sh
# Print which tests the CI has to run, one NAME=true|false per line, from what changed between two commits.
#
#   scripts/changed-parts.sh [BASE [COMMIT]]
#
# Without a known BASE every test runs. So it does when the CI itself changes.
set -eu
cd "$(dirname "$0")/.."
base=${1:-} commit=${2:-HEAD}

part() {
  name=$1; shift
  # An error counts as a change.
  if [ -n "$base" ] && git diff --quiet "$base" "$commit" -- .github/workflows/ci.yml scripts/changed-parts.sh "$@" 2>/dev/null
  then echo "$name=false"
  else echo "$name=true"
  fi
}

# The tests of the backend also use the reference client and the virtual phones service.
part backend backend virtualization scripts/atm_agent.py
part frontend frontend
part app android
# The app and the server together: what Release publishes, and what the test itself needs.
part phone android ':!android/app/src/test' backend ':!backend/tests' frontend \
  virtualization tests/e2e docker-compose.yml .env.example scripts/init-env.sh
