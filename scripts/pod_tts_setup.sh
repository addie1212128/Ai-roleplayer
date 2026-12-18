#!/usr/bin/env bash
# LANTERN cloned-voice TTS — one-time setup + run, on the RunPod GPU pod.
#
# Installs Chatterbox (MIT) into an isolated venv under /workspace (so it
# survives pod restarts), grabs the latest server script from your live site,
# and runs it on the Tailscale network for the VPS to reach.
#
# On the pod:
#     curl -s https://playlantern.world/pod/pod_tts_setup.sh | bash
#
# Override the app URL / paths with env vars if yours differ:
#     LANTERN_APP_URL=https://playlantern.world \
#     LANTERN_TTS_HOME=/workspace/lantern-tts bash pod_tts_setup.sh
set -euo pipefail

APP_URL="${LANTERN_APP_URL:-https://playlantern.world}"
WORK="${LANTERN_TTS_HOME:-/workspace/lantern-tts}"
PORT="${LANTERN_TTS_PORT:-5005}"

echo "[lantern-tts] setup in $WORK (app: $APP_URL, port: $PORT)"
mkdir -p "$WORK"
cd "$WORK"

# ffmpeg lets the model read mp3/m4a/ogg reference clips (wav always works).
if command -v apt-get >/dev/null 2>&1; then
  apt-get update -y >/dev/null 2>&1 && apt-get install -y ffmpeg >/dev/null 2>&1 || \
    echo "[lantern-tts] note: couldn't apt-get ffmpeg; wav clips will still work"
fi

# Isolated venv so it never fights the image's system Python / torch.
if [ ! -d venv ]; then
  python3 -m venv venv
fi
# shellcheck disable=SC1091
. venv/bin/activate
pip install --upgrade pip >/dev/null
echo "[lantern-tts] installing chatterbox-tts + server deps (first run pulls torch — a few minutes)…"
pip install chatterbox-tts fastapi "uvicorn[standard]" soundfile

# Always fetch the current server script from your site (keeps pod in sync).
echo "[lantern-tts] fetching server script from $APP_URL/pod/pod_tts_server.py"
curl -fsSL "$APP_URL/pod/pod_tts_server.py" -o pod_tts_server.py

echo "[lantern-tts] starting on 0.0.0.0:$PORT (first request downloads the model once)"
exec env LANTERN_TTS_PORT="$PORT" python pod_tts_server.py
