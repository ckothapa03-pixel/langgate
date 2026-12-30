#!/bin/sh
# Runs inside the "backup" container: one database dump a day, old ones removed.
# A dump appears under its final name only when it is complete.
set -u
DIR="${BACKUP_DIR:-/backups}"
KEEP_DAYS="${BACKUP_KEEP_DAYS:-14}"
EVERY="${BACKUP_EVERY_SECONDS:-86400}"
umask 077
mkdir -p "$DIR"

while true; do
  name="$DIR/langgate-$(date -u +%Y%m%d-%H%M%S).dump"
  if pg_dump -Fc --no-privileges -f "$name.part"; then
    mv "$name.part" "$name"
    echo "Backup written: $name"
    # Old dumps go only after a new one succeeded.
    find "$DIR" -name 'langgate-*.dump' -mtime "+$KEEP_DAYS" -delete
    wait_for="$EVERY"
  else
    rm -f "$name.part"
    echo "Backup FAILED, trying again in 10 minutes" >&2
    wait_for=600
  fi
  [ "${BACKUP_ONCE:-}" = "true" ] && break
  sleep "$wait_for"
done
