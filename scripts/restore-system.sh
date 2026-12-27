#!/bin/sh
# Rebuild a server from a folder written by backup-system.sh. Refuses to touch an existing installation.
# Put the original .env in place first: ATM_MASTER_KEY must be the same.
#
#   scripts/restore-system.sh /mnt/usb/atm
set -eu
[ $# -eq 1 ] || { sed -n '2,6p' "$0"; exit 2; }
source=$1
cd "$(dirname "$0")/.."
[ -f .env ] || { echo "Manca .env: ripristina quello originale." >&2; exit 1; }
[ -f "$source/database.dump" ] || { echo "Non trovo $source/database.dump" >&2; exit 1; }
data=$(sed -n 's/^ATM_DATA_PATH=//p' .env); data=${data:-./data}
if [ -n "$(ls -A "$data/repositories" 2>/dev/null)" ]; then
  echo "$data/repositories contiene già dei dati: mi fermo." >&2; exit 1
fi
docker compose up -d --wait db
if [ "$(docker compose exec -T db psql -U atm -Atc "SELECT to_regclass('users') IS NOT NULL")" = t ]; then
  echo "Il database contiene già un'installazione: mi fermo." >&2; exit 1
fi
mkdir -p "$data/repositories"
rsync -a "$source/repositories/" "$data/repositories/"
docker compose exec -T db pg_restore -U atm -d atm --no-owner --exit-on-error < "$source/database.dump"
docker compose up -d --wait
echo "Server ripristinato. Avvia un controllo completo dei repository dalla pagina Storage."
