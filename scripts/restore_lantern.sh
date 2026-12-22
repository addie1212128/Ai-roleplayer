#!/usr/bin/env bash
# Restore LANTERN's data/ from an archive made by backup_lantern.sh.
#
# Usage:  restore_lantern.sh <lantern-backup-YYYYMMDD-HHMMSS.tar.gz>
#
# The current data/ is moved aside (never deleted) before the restore, so a
# mistake is always recoverable. Env: LANTERN_DIR (default /opt/lantern).
set -euo pipefail

ARCHIVE="${1:-}"
APP_DIR="${LANTERN_DIR:-/opt/lantern}"
DATA_DIR="$APP_DIR/data"

[ -n "$ARCHIVE" ] && [ -f "$ARCHIVE" ] || {
  echo "usage: $0 <lantern-backup-*.tar.gz>" >&2; exit 1; }

echo "This will REPLACE $DATA_DIR with the contents of:"
echo "  $ARCHIVE"
printf "Type 'yes' to proceed: "
read -r ans
[ "$ans" = "yes" ] || { echo "Aborted."; exit 1; }

# Stop the app so nothing writes mid-restore (best effort).
systemctl stop lantern 2>/dev/null || echo "(couldn't stop the lantern service — stop it yourself if it's running)"

work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT
tar -xzf "$ARCHIVE" -C "$work"
src="$(find "$work" -maxdepth 3 -type d -name data | head -1)"
[ -n "$src" ] || { echo "Archive has no data/ directory — is this a LANTERN backup?" >&2; exit 1; }

if [ -d "$DATA_DIR" ]; then
  safety="$DATA_DIR.before-restore-$(date +%Y%m%d-%H%M%S)"
  mv "$DATA_DIR" "$safety"
  echo "Current data moved aside to: $safety"
fi
mkdir -p "$DATA_DIR"
cp -a "$src/." "$DATA_DIR/"
echo "Restore complete. Start the app again:  sudo systemctl start lantern"
