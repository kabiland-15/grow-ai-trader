#!/usr/bin/env bash
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-./backups}"
TIMESTAMP="$(date +%Y%m%d_%H%M%S)"
mkdir -p "$BACKUP_DIR"

MYSQL_HOST="${MYSQL_HOST:-localhost}"
MYSQL_USER="${MYSQL_USER:-trader}"
MYSQL_DB="${MYSQL_DB:-grow_ai_trader}"

mysqldump -h "$MYSQL_HOST" -u "$MYSQL_USER" "$MYSQL_DB" | gzip > "$BACKUP_DIR/${MYSQL_DB}_${TIMESTAMP}.sql.gz"
find "$BACKUP_DIR" -name "*.sql.gz" -mtime +14 -delete
echo "Backup written: $BACKUP_DIR/${MYSQL_DB}_${TIMESTAMP}.sql.gz"
