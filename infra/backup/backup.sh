#!/bin/bash
set -euo pipefail
umask 077

BACKUP_DIR="${BACKUP_DIR:-data/backup}"
VAULT_DIR="${VAULT_DIR:-data/vault}"
LIBRARY_DIR="${LIBRARY_DIR:-data/library}"
STATUS_DIR="${STATUS_DIR:-data/status}"
SECRETS_DIR="${SECRETS_DIR:-secrets}"
RESTIC_REPOSITORY="${RESTIC_REPOSITORY:-/mnt/backup/restic}"
RESTIC_PASSWORD_FILE="${RESTIC_PASSWORD_FILE:-$SECRETS_DIR/restic_password}"
export RESTIC_PASSWORD_FILE

DUMP_TMP=""
STATUS_TMP=""
BACKUP_OK=0

write_status() {
    local ok="$1"
    local at
    at=$(date -u +"%Y-%m-%dT%H:%M:%S+00:00")
    mkdir -p "$STATUS_DIR"
    STATUS_TMP="$STATUS_DIR/.backup.json.tmp.$$"
    printf '{"ok": %s, "at": "%s"}\n' "$ok" "$at" > "$STATUS_TMP"
    mv -f "$STATUS_TMP" "$STATUS_DIR/backup.json"
    STATUS_TMP=""
}

cleanup() {
    if [ -n "$DUMP_TMP" ]; then
        rm -f "$DUMP_TMP"
    fi
    if [ -n "$STATUS_TMP" ]; then
        rm -f "$STATUS_TMP"
    fi
    if [ "$BACKUP_OK" -eq 0 ]; then
        write_status "false" 2>/dev/null || true
    fi
}
trap cleanup EXIT

# DUMP step: Nightly postgres dump (atomic temp file, fail on error or empty dump)
mkdir -p "$BACKUP_DIR/pg"
TS=$(date -u +"%Y%m%d_%H%M%SZ")
DUMP_FILE="$BACKUP_DIR/pg/techradar-${TS}.dump"
DUMP_TMP="${DUMP_FILE}.tmp.$$"

if ! docker compose exec -T postgres pg_dump -Fc -U tr_migrator --exclude-table-data=techradar.bank_credentials -d techradar > "$DUMP_TMP"; then
    echo "ERROR: pg_dump failed" >&2
    exit 1
fi
if [ ! -s "$DUMP_TMP" ]; then
    echo "ERROR: pg_dump produced an empty dump file" >&2
    exit 1
fi
mv -f "$DUMP_TMP" "$DUMP_FILE"
DUMP_TMP=""

# Rotate local dumps: keep newest 14
# shellcheck disable=SC2012
ls -1t "$BACKUP_DIR/pg"/techradar-*.dump 2>/dev/null | tail -n +15 | xargs -r rm -f

# RESTIC snapshot step: Weekly snapshot on Sunday if repository mounted and password file exists
if [ "$(date +%u)" -eq 7 ] && [ -d "$RESTIC_REPOSITORY" ] && [ -f "$RESTIC_PASSWORD_FILE" ]; then
    mkdir -p "$VAULT_DIR" "$LIBRARY_DIR" 2>/dev/null || true

    # Honeytoken files are skipped through restic-excludes.txt. The backup never
    # reads the honeytoken directory: that would set off the tr_honey audit watch.
    # The library (originals, chapter text, summaries) is backed up; its media/ folder
    # (extracted audio, re-creatable from the originals) is not (SEC-43).
    restic -r "$RESTIC_REPOSITORY" backup "$BACKUP_DIR/pg" "$VAULT_DIR" "$SECRETS_DIR" "$LIBRARY_DIR" --exclude-file infra/backup/restic-excludes.txt --exclude "$LIBRARY_DIR/media"
    restic -r "$RESTIC_REPOSITORY" forget --keep-weekly 8 --keep-monthly 12 --prune
fi

write_status "true"
BACKUP_OK=1
