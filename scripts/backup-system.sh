#!/bin/sh
# Copy the whole system to DESTINATION: a folder, or an rclone remote such as "gdrive:atm".
# The worker is paused so that repositories do not change during the copy; uploads keep working.
#
#   scripts/backup-system.sh /mnt/usb/atm
#   scripts/backup-system.sh gdrive:android-time-machine
set -eu
umask 077
[ $# -eq 1 ] || { sed -n '2,7p' "$0"; exit 2; }
destination=$1
cd "$(dirname "$0")/.."
data=$(sed -n 's/^ATM_DATA_PATH=//p' .env); data=${data:-./data}
work=$(mktemp -d)
resume() { rm -rf "$work"; docker compose start worker >/dev/null; }
trap resume EXIT
trap 'exit 130' INT TERM

docker compose stop worker
docker compose exec -T db pg_dump -U atm -Fc atm > "$work/database.dump"
[ -s "$work/database.dump" ]

case $destination in
  *:*)
    # Files removed by a prune are kept aside for a while instead of being deleted at once.
    rclone sync "$data/repositories" "$destination/repositories" --exclude 'locks/**' \
      --exclude '*/locks/**' --backup-dir "$destination/removed/$(date +%Y%m%d-%H%M%S)"
    rclone copy "$work/database.dump" "$destination/" ;;
  *)
    mkdir -p "$destination/repositories"
    rsync -a --delete --exclude '/*/locks/*' "$data/repositories/" "$destination/repositories/"
    cp "$work/database.dump" "$destination/" ;;
esac
echo "Copia completata in $destination. Il file .env non è incluso: conservalo a parte, contiene ATM_MASTER_KEY."
