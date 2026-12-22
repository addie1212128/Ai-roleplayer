#!/usr/bin/env bash
# Consistent, rotated backup of LANTERN's data (SQLite DB + media / vectors).
#
# Safe to run while the app is live: the SQLite database is captured with the
# online-backup API (WAL-safe, a clean point-in-time copy even mid-write), and
# everything else under data/ (avatars, backgrounds, voice clips, vectors,
# profile photos, any legacy JSON) is copied as-is. Old archives are rotated.
#
# Env:
#   LANTERN_DIR          app root            (default /opt/lantern)
#   LANTERN_BACKUP_DIR   where archives go   (default $LANTERN_DIR/backups)
#   LANTERN_BACKUP_KEEP  how many to keep    (default 14)
#
# Cron (daily at 03:17):  17 3 * * *  /opt/lantern/scripts/backup_lantern.sh
set -euo pipefail

APP_DIR="${LANTERN_DIR:-/opt/lantern}"
DATA_DIR="$APP_DIR/data"
OUT_DIR="${LANTERN_BACKUP_DIR:-$APP_DIR/backups}"
KEEP="${LANTERN_BACKUP_KEEP:-14}"
DB="$DATA_DIR/lantern.db"

[ -d "$DATA_DIR" ] || { echo "No data dir at $DATA_DIR" >&2; exit 1; }
mkdir -p "$OUT_DIR"

ts="$(date +%Y%m%d-%H%M%S)"
name="lantern-backup-$ts"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
stage="$work/$name/data"
mkdir -p "$stage"

# 1) Everything in data/ EXCEPT the live DB files — copied verbatim via a tar
#    pipe (preserves perms, handles any tree). The backups dir is excluded in
#    case someone points LANTERN_BACKUP_DIR inside data/.
( cd "$DATA_DIR" && tar \
    --exclude='./lantern.db' --exclude='./lantern.db-wal' --exclude='./lantern.db-shm' \
    --exclude='./backups' \
    -cf - . ) | ( cd "$stage" && tar -xf - )

# 2) A consistent snapshot of the SQLite DB (online backup — survives concurrent
#    writes). Falls back to a plain copy of the db + WAL/SHM if python3 is absent.
if [ -f "$DB" ]; then
  if command -v python3 >/dev/null 2>&1; then
    python3 - "$DB" "$stage/lantern.db" <<'PY'
import sqlite3, sys
src = sqlite3.connect(sys.argv[1])
dst = sqlite3.connect(sys.argv[2])
with dst:
    src.backup(dst)
dst.close(); src.close()
PY
  else
    cp -a "$DB" "$stage/lantern.db"
    [ -f "$DB-wal" ] && cp -a "$DB-wal" "$stage/" || true
    [ -f "$DB-shm" ] && cp -a "$DB-shm" "$stage/" || true
  fi
fi

archive="$OUT_DIR/$name.tar.gz"
tar -czf "$archive" -C "$work" "$name"
echo "Backup written: $archive ($(du -h "$archive" | cut -f1))"

# 3) Rotate: keep the newest $KEEP.
mapfile -t old < <(ls -1t "$OUT_DIR"/lantern-backup-*.tar.gz 2>/dev/null | tail -n +$((KEEP + 1)) || true)
if [ "${#old[@]}" -gt 0 ]; then
  rm -f "${old[@]}"
  echo "Rotated: removed ${#old[@]} old backup(s), keeping newest $KEEP."
fi
