#!/usr/bin/env bash
# LANTERN cloned-voice TTS — one-time setup + run, on the RunPod GPU pod.
#
# Installs Chatterbox (MIT) into the pod's EXISTING Python (a RunPod image already
# ships CUDA-enabled PyTorch there), grabs the latest server script from your site,
# and runs it on :5005 for the VPS to reach over Tailscale. No venv — RunPod images
# are conda/system-python based and `python3 -m venv` is unreliable on them, and a
# venv in /workspace would break on the next pod restart anyway.
#
# On the pod (pod_watchdog.sh runs this for you):
#     curl -s https://playlantern.world/pod/pod_tts_setup.sh | bash
#
# Only one copy runs at a time: started again (by hand or by the watchdog) while
# the server is installing, loading or running, this exits straight away.
#
# Overrides (env vars): LANTERN_APP_URL, LANTERN_TTS_HOME, LANTERN_TTS_PORT,
# LANTERN_TTS_PYTHON (point at a specific python if `python3` isn't the one with torch),
# LANTERN_POD_STATE (where the run lock lives).
set -euo pipefail

APP_URL="${LANTERN_APP_URL:-https://playlantern.world}"
WORK="${LANTERN_TTS_HOME:-/workspace/lantern-tts}"
PORT="${LANTERN_TTS_PORT:-5005}"
PY="${LANTERN_TTS_PYTHON:-python3}"
STATE="${LANTERN_POD_STATE:-/root/lantern-pod}"

# One copy at a time. The lock stays held by the server process (exec keeps fd 9).
mkdir -p "$STATE"
if command -v flock >/dev/null 2>&1; then
  exec 9>"$STATE/tts.lock"
  if ! flock -n 9; then
    echo "[lantern-tts] already running or starting — not starting a second copy"
    exit 0
  fi
fi

echo "[lantern-tts] setup in $WORK (app: $APP_URL, port: $PORT, python: $PY)"
mkdir -p "$WORK"
cd "$WORK"

# ffmpeg lets the model read mp3/m4a/ogg reference clips (wav always works).
if command -v apt-get >/dev/null 2>&1; then
  apt-get update -y >/dev/null 2>&1 && apt-get install -y ffmpeg >/dev/null 2>&1 || \
    echo "[lantern-tts] note: couldn't apt-get ffmpeg; wav clips will still work"
fi

# Make sure pip is available for the chosen Python.
if ! "$PY" -m pip --version >/dev/null 2>&1; then
  "$PY" -m ensurepip --upgrade >/dev/null 2>&1 || true
fi

echo "[lantern-tts] installing chatterbox-tts + server deps into $PY (first run can take a few minutes)…"
"$PY" -m pip install --upgrade pip >/dev/null
"$PY" -m pip install chatterbox-tts fastapi "uvicorn[standard]" soundfile

# Chatterbox pins its own torch/torchaudio; a leftover, mismatched torchvision from
# the base image then fails to load ("operator torchvision::nms does not exist") and
# breaks transformers' imports. Chatterbox is audio-only and never uses torchvision,
# so drop it rather than chase a matching build.
"$PY" -m pip uninstall -y torchvision >/dev/null 2>&1 && \
  echo "[lantern-tts] removed mismatched torchvision" || true

# Show whether CUDA is visible — you want cuda=True to use the A6000.
"$PY" - <<'PYEOF' || true
try:
    import torch
    print(f"[lantern-tts] torch {torch.__version__}  cuda={torch.cuda.is_available()}")
except Exception as e:
    print(f"[lantern-tts] torch check failed: {e}")
PYEOF

echo "[lantern-tts] fetching server script from $APP_URL/pod/pod_tts_server.py"
curl -fsSL "$APP_URL/pod/pod_tts_server.py" -o pod_tts_server.py

echo "[lantern-tts] starting on 0.0.0.0:$PORT (first request downloads the model once)"
exec env LANTERN_TTS_PORT="$PORT" "$PY" pod_tts_server.py
