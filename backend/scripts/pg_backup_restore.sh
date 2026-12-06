#!/usr/bin/env bash
# QPE PostgreSQL Backup, Integrity Verification & Disposable Restore Helper
# Uses environment variables only (PGHOST, PGPORT, PGUSER, PGDATABASE, PGPASSWORD or DATABASE_URL).
# NEVER hardcode credentials or target production databases for restore.

set -euo pipefail

ACTION="${1:-}"
TARGET_FILE="${2:-}"
CONFIRM_FLAG="${3:-}"

usage() {
  echo "Usage:"
  echo "  $0 backup <output_file.dump>"
  echo "  $0 verify <backup_file.dump>"
  echo "  $0 restore-disposable <backup_file.dump> --confirm-disposable-restore"
  exit 1
}

if [[ -z "$ACTION" || -z "$TARGET_FILE" ]]; then
  usage
fi

require_cmd() {
  if ! command -v "$1" >/dev/null 2>&1; then
    echo "ERROR: Required command '$1' not found. Run in Linux/macOS Bash with PostgreSQL client tools installed." >&2
    exit 4
  fi
}

case "$ACTION" in
  backup)
    require_cmd pg_dump
    require_cmd sha256sum
    echo "[QPE Backup] Creating custom-format PostgreSQL dump at ${TARGET_FILE}..."
    pg_dump --format=custom --no-owner --no-privileges --file="$TARGET_FILE"
    sha256sum "$TARGET_FILE" > "${TARGET_FILE}.sha256"
    echo "[QPE Backup] Completed. Verify both DB dump and report artifacts directory are archived."
    ;;
  verify)
    if [[ ! -f "$TARGET_FILE" ]]; then
      echo "ERROR: Backup file '${TARGET_FILE}' does not exist." >&2
      exit 5
    fi
    require_cmd sha256sum
    require_cmd pg_restore
    echo "[QPE Verify] Checking backup archive integrity for ${TARGET_FILE}..."
    if [[ -f "${TARGET_FILE}.sha256" ]]; then
      sha256sum -c "${TARGET_FILE}.sha256"
    fi
    pg_restore --list "$TARGET_FILE" > /dev/null
    echo "[QPE Verify] Archive table of contents verified."
    ;;
  restore-disposable)
    if [[ "$CONFIRM_FLAG" != "--confirm-disposable-restore" ]]; then
      echo "ERROR: Destructive restore aborted. Pass --confirm-disposable-restore against a DISPOSABLE target DB only." >&2
      exit 2
    fi
    env_mode="${APP_ENV:-${ENVIRONMENT:-}}"
    env_mode_lower="$(echo "$env_mode" | tr '[:upper:]' '[:lower:]')"
    if [[ "$env_mode_lower" == "production" || "$env_mode_lower" == "prod" ]]; then
      echo "ERROR: Refusing to run restore when APP_ENV/ENVIRONMENT=${env_mode}." >&2
      exit 3
    fi
    if [[ ! -f "$TARGET_FILE" ]]; then
      echo "ERROR: Backup file '${TARGET_FILE}' does not exist." >&2
      exit 5
    fi
    require_cmd pg_restore
    echo "[QPE Restore] Restoring ${TARGET_FILE} into disposable target database..."
    pg_restore --clean --if-exists --no-owner --no-privileges --dbname="${PGDATABASE:?PGDATABASE must be set}" "$TARGET_FILE"
    echo "[QPE Restore] Post-restore check: run 'alembic current' and row-count sanity checks."
    ;;
  *)
    usage
    ;;
esac
