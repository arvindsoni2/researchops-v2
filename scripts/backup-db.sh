#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DB="${PROJECT_DIR}/researchops.db"
BACKUPS="${PROJECT_DIR}/backups"
KEEP=14

mkdir -p "${BACKUPS}"

if [ ! -f "${DB}" ]; then
    echo "Database not found at ${DB} — nothing to back up."
    exit 0
fi

DEST="${BACKUPS}/researchops-$(date +%F).db"
sqlite3 "${DB}" ".backup ${DEST}"
echo "Backup written to ${DEST}"

# Remove backups older than KEEP days
find "${BACKUPS}" -name "researchops-*.db" -mtime "+${KEEP}" -delete
echo "Kept last ${KEEP} backups."
