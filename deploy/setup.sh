#!/usr/bin/env bash
# LANTERN app-side setup — run from the repo root (e.g. /opt/lantern) as the
# user that will run the service. Idempotent: safe to re-run after `git pull`.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "==> Creating/refreshing the Python venv + dependencies…"
python3 -m venv .venv
./.venv/bin/pip install --quiet --upgrade pip
./.venv/bin/pip install --quiet -r requirements.txt

echo "==> App code is ready."
echo "   Next (one-time, needs sudo): see deploy/README.md for the systemd + Caddy steps."
