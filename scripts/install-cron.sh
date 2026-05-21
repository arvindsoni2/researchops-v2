#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PROJECT_DIR}/.venv/bin/python"
CRON_LINE="*/5 * * * * cd ${PROJECT_DIR} && ${PYTHON} -m researchops.dispatcher >> ${PROJECT_DIR}/logs/dispatcher.log 2>&1"

# Ensure logs/ exists
mkdir -p "${PROJECT_DIR}/logs"

# Idempotent: add only if not already present
if crontab -l 2>/dev/null | grep -qF "researchops.dispatcher"; then
    echo "Cron line already installed — nothing to do."
else
    (crontab -l 2>/dev/null; echo "${CRON_LINE}") | crontab -
    echo "Installed cron line:"
    echo "  ${CRON_LINE}"
fi
