#!/bin/sh
# Create the key that signs the companion, once and for all. Needs a JDK, openssl and the Android SDK.
#
#   scripts/create-signing-key.sh FOLDER [OLD.jks OLD_PASSWORD]
#
# FOLDER must be outside of the repository. With the keystore of an earlier key it also writes key-lineage: phones
# with an app signed by that key accept the new one as an update, without losing its data.
set -eu
folder=${1:?indica una cartella fuori dal repository} old=${2:-} old_password=${3:-}
umask 077
mkdir -p "$folder"
folder=$(cd "$folder" && pwd)
! git -C "$folder" rev-parse --is-inside-work-tree >/dev/null 2>&1 || { echo "$folder è in un repository git: la chiave non deve starci." >&2; exit 1; }
[ ! -e "$folder/atm.jks" ] || { echo "$folder/atm.jks esiste già: non la sostituisco." >&2; exit 1; }
ATM_KEYSTORE_PASSWORD=$(openssl rand -hex 24)
export ATM_KEYSTORE_PASSWORD
keytool -genkeypair -keystore "$folder/atm.jks" -storetype PKCS12 -alias atm -keyalg RSA -keysize 4096 -validity 20000 \
  -storepass:env ATM_KEYSTORE_PASSWORD -dname "CN=Android Time Machine"
printf '%s' "$ATM_KEYSTORE_PASSWORD" > "$folder/password.txt"
if [ -n "$old" ]; then
  export OLD_PASSWORD="$old_password"
  tools=$(find "${ANDROID_HOME:?set ANDROID_HOME}/build-tools" -mindepth 1 -maxdepth 1 | sort -V | tail -n 1)
  # The old key keeps no power over the new app: it only explains where the installed one came from.
  apksigner=$tools/apksigner
  [ -e "$apksigner" ] || apksigner=$tools/apksigner.bat
  "$apksigner" rotate --out "$folder/key-lineage" --old-signer --ks "$old" --ks-pass env:OLD_PASSWORD \
    --set-installed-data true --set-shared-uid false --set-permission false --set-rollback false --set-auth false \
    --new-signer --ks "$folder/atm.jks" --ks-pass env:ATM_KEYSTORE_PASSWORD
fi
echo "Chiave creata in $folder. Conservane una copia altrove: senza, l'app installata non si può più aggiornare."
echo "I passi per darla a GitHub sono in docs/RELEASES.md."
