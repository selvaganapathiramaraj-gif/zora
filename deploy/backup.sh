#!/bin/sh
# Back up the ZORA database to backups/zora-YYYY-MM-DD-HHMM.dump and keep the newest 14.
# Usage (from the repository root): sh deploy/backup.sh
# Schedule it daily with cron, for example:
#   0 2 * * * cd /home/ubuntu/zora && sh deploy/backup.sh >> backups/backup.log 2>&1
#
# Optional off-server copy: set BACKUP_S3_BUCKET in .env (bucket name, or bucket/folder)
# and each backup is also copied to s3://BUCKET/zora/. Needs the AWS CLI and permission
# to write there (on EC2, an instance role). Unset: no copy is made.
set -eu
cd "$(dirname "$0")/.."

# The environment wins; otherwise read the value from .env (the shell does not load it).
if [ -z "${BACKUP_S3_BUCKET:-}" ] && [ -f .env ]; then
  BACKUP_S3_BUCKET=$(sed -n 's/^BACKUP_S3_BUCKET=//p' .env | tail -n 1 | tr -d '"'"'"' \r')
fi

mkdir -p backups
file="backups/zora-$(date +%Y-%m-%d-%H%M).dump"
docker compose exec -T db pg_dump -U zora -d zora --format=custom > "$file"
# A dump that is empty or tiny means something went wrong.
[ "$(wc -c < "$file")" -gt 10000 ] || { echo "backup looks wrong: $file" >&2; exit 1; }
ls -1t backups/zora-*.dump | tail -n +15 | xargs -r rm --
echo "saved $file"

if [ -n "${BACKUP_S3_BUCKET:-}" ]; then
  command -v aws >/dev/null 2>&1 || { echo "BACKUP_S3_BUCKET is set but the aws command is missing; $file was kept locally only" >&2; exit 1; }
  aws s3 cp --only-show-errors "$file" "s3://${BACKUP_S3_BUCKET%/}/zora/$(basename "$file")"
  echo "copied to s3://${BACKUP_S3_BUCKET%/}/zora/$(basename "$file")"
fi
