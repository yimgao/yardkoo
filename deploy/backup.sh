#!/bin/sh
# Daily Yardkoo backup: SQLite hot backup (never a plain copy of a live file)
# plus the media folder, rotated for 14 days, with an optional off-site copy.
#
# cron example (see deploy/cron.example):
#   30 3 * * * /opt/yardkoo/deploy/backup.sh >> /var/log/yardkoo-backup.log 2>&1
#
# Optional off-site sync: set YARDKOO_BACKUP_REMOTE in deploy/env or the
# environment to an rclone remote (e.g. "r2:yardkoo-backups"). Requires rclone.

set -eu

APP_DIR="${YARDKOO_DIR:-/opt/yardkoo}"
DB_PATH="${YARDKOO_DB:-$APP_DIR/data/yardkoo.sqlite3}"
MEDIA_DIR="$APP_DIR/data/media"
BACKUP_DIR="${YARDKOO_BACKUP_DIR:-$APP_DIR/backups}"
KEEP_DAYS=14
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
OUT="$BACKUP_DIR/$STAMP"

[ -f "$DB_PATH" ] || { echo "no database at $DB_PATH" >&2; exit 1; }
mkdir -p "$OUT"

# Hot backup: SQLite's own consistent snapshot while the app keeps running.
if command -v sqlite3 >/dev/null 2>&1; then
    sqlite3 "$DB_PATH" ".backup '$OUT/yardkoo.sqlite3'"
else
    "$APP_DIR/.venv/bin/python" - "$DB_PATH" "$OUT/yardkoo.sqlite3" <<'PY'
import sqlite3, sys
source, target = sys.argv[1], sys.argv[2]
with sqlite3.connect(source) as from_db:
    with sqlite3.connect(target) as to_db:
        from_db.backup(to_db)
PY
fi

# Integrity evidence in the log for every run.
sqlite3 "$OUT/yardkoo.sqlite3" "PRAGMA integrity_check;" || true

# Evidence photos travel with the database.
if [ -d "$MEDIA_DIR" ]; then
    mkdir -p "$OUT/media"
    cp -R "$MEDIA_DIR/." "$OUT/media/"
fi

# Ship the whole snapshot off-site when an rclone remote is configured.
REMOTE="${YARDKOO_BACKUP_REMOTE:-}"
if [ -n "$REMOTE" ] && command -v rclone >/dev/null 2>&1; then
    rclone copy "$OUT" "$REMOTE/$STAMP" --transfers 8
fi

# Local rotation: keep KEEP_DAYS days of snapshots.
find "$BACKUP_DIR" -mindepth 1 -maxdepth 1 -type d -mtime +"$KEEP_DAYS" -exec rm -rf {} +

echo "backup written to $OUT"
