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

# Venv WITH system site-packages, so it reuses the RunPod image's CUDA-enabled
# PyTorch instead of pip pulling a CPU-only wheel (which would ignore the GPU).
if [ ! -d venv ]; then
  python3 -m venv --system-site-packages venv
fi
# shellcheck disable=SC1091
. venv/bin/activate
pip install --upgrade pip >/dev/null
echo "[lantern-tts] installing chatterbox-tts + server deps (first run can take a few minutes)…"
pip install chatterbox-tts fastapi "uvicorn[standard]" soundfile

# Show whether CUDA is visible — you want cuda=True to use the A6000.
python - <<'PY' || true
try:
    import torch
    print(f"[lantern-tts] torch {torch.__version__}  cuda={torch.cuda.is_available()}")
except Exception as e:
    print(f"[lantern-tts] torch check failed: {e}")
PY

# Always fetch the current server script from your site (keeps pod in sync).
echo "[lantern-tts] fetching server script from $APP_URL/pod/pod_tts_server.py"
curl -fsSL "$APP_URL/pod/pod_tts_server.py" -o pod_tts_server.py

echo "[lantern-tts] starting on 0.0.0.0:$PORT (first request downloads the model once)"
exec env LANTERN_TTS_PORT="$PORT" python pod_tts_server.py
