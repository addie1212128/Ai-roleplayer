#!/usr/bin/env bash
# LANTERN image generation (Stable Diffusion) — one-time setup + run, on the pod.
#
# Installs 🤗 diffusers into the pod's EXISTING Python (RunPod images ship
# CUDA-enabled PyTorch), grabs the latest server script from your site, and runs
# it on :5006 for the VPS to reach over Tailscale. No venv (same reasoning as the
# TTS setup). Unlike TTS, this keeps the base image's torch/torchvision as-is —
# diffusers works with them.
#
# On the pod:
#     curl -s https://playlantern.world/pod/pod_sd_setup.sh | bash
#
# Overrides (env vars): LANTERN_APP_URL, LANTERN_SD_HOME, LANTERN_SD_PORT,
# LANTERN_SD_MODEL, LANTERN_SD_PYTHON.
set -euo pipefail

APP_URL="${LANTERN_APP_URL:-https://playlantern.world}"
WORK="${LANTERN_SD_HOME:-/workspace/lantern-sd}"
PORT="${LANTERN_SD_PORT:-5006}"
PY="${LANTERN_SD_PYTHON:-python3}"
MODEL="${LANTERN_SD_MODEL:-stabilityai/sdxl-turbo}"

echo "[lantern-sd] setup in $WORK (app: $APP_URL, port: $PORT, model: $MODEL, python: $PY)"
mkdir -p "$WORK"
cd "$WORK"

if ! "$PY" -m pip --version >/dev/null 2>&1; then
  "$PY" -m ensurepip --upgrade >/dev/null 2>&1 || true
fi

echo "[lantern-sd] installing diffusers + server deps into $PY (first run can take a few minutes)…"
"$PY" -m pip install --upgrade pip >/dev/null
"$PY" -m pip install "diffusers[torch]" transformers accelerate safetensors fastapi "uvicorn[standard]"

# Show whether CUDA is visible — you want cuda=True to use the A6000.
"$PY" - <<'PYEOF' || true
try:
    import torch
    print(f"[lantern-sd] torch {torch.__version__}  cuda={torch.cuda.is_available()}")
except Exception as e:
    print(f"[lantern-sd] torch check failed: {e}")
PYEOF

echo "[lantern-sd] fetching server script from $APP_URL/pod/pod_sd_server.py"
curl -fsSL "$APP_URL/pod/pod_sd_server.py" -o pod_sd_server.py

echo "[lantern-sd] starting on 0.0.0.0:$PORT (first request downloads the model once)"
exec env LANTERN_SD_PORT="$PORT" LANTERN_SD_MODEL="$MODEL" "$PY" pod_sd_server.py
