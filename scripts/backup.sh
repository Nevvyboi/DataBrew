#!/bin/bash
# DataBrew Database Backup
# Runs via cron: 0 2 * * * /app/scripts/backup.sh
# Keeps 30 days of backups locally

set -e

DATE=$(date +%Y-%m-%d_%H%M)
BACKUP_DIR="/backups"
FILENAME="databrew_${DATE}.sql.gz"

echo "[$(date)] Starting backup..."

# Dump and compress
docker exec databrew-db-1 pg_dump \
  -U ${DB_USER:-databrew_user} \
  -d ${DB_NAME:-databrew} \
  --no-owner \
  --no-acl | gzip > "${BACKUP_DIR}/${FILENAME}"

echo "[$(date)] Dump complete: ${FILENAME} ($(du -h ${BACKUP_DIR}/${FILENAME} | cut -f1))"

# Upload to S3-compatible storage (optional)
if command -v aws &> /dev/null; then
  aws s3 cp "${BACKUP_DIR}/${FILENAME}" \
    "s3://databrew-backups/${FILENAME}" \
    --endpoint-url https://fsn1.your-objectstorage.com
  echo "[$(date)] Uploaded to S3"
fi

# Prune old local backups (keep 30 days)
find "${BACKUP_DIR}" -name "databrew_*.sql.gz" -mtime +30 -delete
echo "[$(date)] Cleanup done"
