#!/bin/sh
# Print the version to release for a component, or nothing if it has not changed since its last release.
#
#   scripts/next-version.sh app|server [COMMIT]
#
# The first two numbers are chosen by hand, in android/version and backend/version. The last one grows by itself
# and starts again from 0 when they change. App and server have numbers of their own: tags app-v* and server-v*.
set -eu
cd "$(dirname "$0")/.."
component=${1:-} commit=${2:-HEAD}
case $component in
  app)    file=android/version; set -- android ':!android/app/src/test' ':!android/app/src/androidTest' ;;
  server) file=backend/version; set -- backend frontend ':!backend/tests' ;;
  *) sed -n '2,8p' "$0"; exit 2 ;;
esac
base=$(git show "$commit:$file" | tr -d '[:space:]')
echo "$base" | grep -Eqx '(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})' || { echo "$file: '$base' non è del tipo 1.2" >&2; exit 1; }

last=$(git tag --list "$component-v*" --sort=-version:refname | head -n 1)
if [ -n "$last" ]; then
  # Also when an old run is repeated: it must not publish old code under a newer number.
  ! git merge-base --is-ancestor "$commit" "$last" || exit 0
  ! git diff --quiet "$last" "$commit" -- "$@" || exit 0
  newest=$(printf '%s\n%s\n' "${last#"$component-v"}" "$base.999999" | sort -V | tail -n 1)
  [ "$newest" = "$base.999999" ] || { echo "$file: $base viene prima di $last, già pubblicata" >&2; exit 1; }
fi
previous=$(git tag --list "$component-v$base.*" --sort=-version:refname | head -n 1)
build=0
[ -z "$previous" ] || build=$((${previous##*.} + 1))
[ "$build" -le 999 ] || { echo "$file: aumenta il secondo numero, il terzo è arrivato a 999" >&2; exit 1; }
echo "$base.$build"
