#!/bin/sh
# Restore the ZORA database from a dump made by backup.sh (or by pg_dump --format=custom
# on the Mac, to move the data). This REPLACES the current data.
# Usage (from the repository root): sh deploy/restore.sh backups/zora-....dump
set -eu
cd "$(dirname "$0")/.."
dump="${1:?usage: sh deploy/restore.sh FILE.dump}"
[ -f "$dump" ] || { echo "no such file: $dump" >&2; exit 1; }
printf "This replaces all ZORA data with %s. Type yes to continue: " "$dump"
read -r answer
[ "$answer" = "yes" ] || { echo "stopped"; exit 1; }
docker compose stop app
docker compose exec -T db pg_restore -U zora -d zora --clean --if-exists --no-owner < "$dump"
docker compose start app
echo "restored $dump"
