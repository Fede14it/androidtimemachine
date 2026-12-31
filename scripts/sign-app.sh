#!/bin/sh
# Sign the companion with the release key. The passwords come from the environment, never from the arguments.
#
#   ATM_KEYSTORE=atm.jks ATM_KEYSTORE_PASSWORD=... scripts/sign-app.sh UNSIGNED.apk SIGNED.apk
#
# ATM_KEY_LINEAGE, if set, is the file that lets phones with an app signed by an earlier key accept this one:
# see docs/RELEASES.md. Android 10, the oldest supported, reads the v3 signature: the older ones are not needed.
set -eu
: "${ATM_KEYSTORE:?}" "${ATM_KEYSTORE_PASSWORD:?}"
input=${1:?} output=${2:?}
tools=$(find "${ANDROID_HOME:?set ANDROID_HOME}/build-tools" -mindepth 1 -maxdepth 1 | sort -V | tail -n 1)
aligned=$(mktemp)
trap 'rm -f "$aligned"' EXIT
"$tools/zipalign" -f -P 16 4 "$input" "$aligned"
set -- --ks "$ATM_KEYSTORE" --ks-pass env:ATM_KEYSTORE_PASSWORD --v1-signing-enabled false --v2-signing-enabled false
[ -z "${ATM_KEY_LINEAGE:-}" ] || set -- "$@" --lineage "$ATM_KEY_LINEAGE" --rotation-min-sdk-version 28
"$tools/apksigner" sign "$@" --out "$output" "$aligned"
rm -f "$output.idsig"
"$tools/apksigner" verify --print-certs "$output"
