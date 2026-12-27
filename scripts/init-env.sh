#!/bin/sh
# Create .env with random secrets. Never overwrites an existing file.
set -eu
cd "$(dirname "$0")/.."
[ ! -e .env ] || { echo ".env esiste già: non lo modifico." >&2; exit 1; }
umask 077
password=$(openssl rand -hex 12)
sed -e "s|^ATM_SECRET_KEY=.*|ATM_SECRET_KEY=$(openssl rand -hex 32)|" \
    -e "s|^ATM_MASTER_KEY=.*|ATM_MASTER_KEY=$(openssl rand -hex 32)|" \
    -e "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(openssl rand -hex 24)|" \
    -e "s|^ATM_ADMIN_PASSWORD=.*|ATM_ADMIN_PASSWORD=$password|" \
    .env.example > .env
echo "Creato .env. Accesso iniziale: admin / $password"
echo "Salva ATM_MASTER_KEY in un posto sicuro fuori da questo server: senza, i backup sono illeggibili."
