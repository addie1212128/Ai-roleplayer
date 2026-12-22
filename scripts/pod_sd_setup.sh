#!/usr/bin/env bash
# LANTERN image generation (Stable Diffusion) — one-time setup + run, on the pod.
#
# Installs 🤗 diffusers into its OWN isolated virtualenv under /workspace, so its
# torch/transformers/diffusers can never collide with the ones Chatterbox (TTS)
# and Ollama rely on. (Sharing the base Python caused a diffusers↔transformers
# version clash — the FLAX_WEIGHTS_NAME import error.) The venv gets its own
# CUDA torch; everything is cached on /workspace and survives pod restarts.
#
# On the pod:
#     curl -s https://playlantern.world/pod/pod_sd_setup.sh | bash
#
# Overrides (env vars): LANTERN_APP_URL, LANTERN_SD_HOME, LANTERN_SD_PORT,
# LANTERN_SD_MODEL, LANTERN_SD_PYTHON (the base python used to build the venv).
set -euo pipefail

APP_URL="${LANTERN_APP_URL:-https://playlantern.world}"
WORK="${LANTERN_SD_HOME:-/workspace/lantern-sd}"
VENV="$WORK/venv"
PORT="${LANTERN_SD_PORT:-5006}"
BASEPY="${LANTERN_SD_PYTHON:-python3}"
MODEL="${LANTERN_SD_MODEL:-stabilityai/sdxl-turbo}"

echo "[lantern-sd] setup in $WORK — ISOLATED venv (can't disturb the LLM or TTS)"
mkdir -p "$WORK"
cd "$WORK"

# Build the isolated environment. venv first; if this pod's base python can't
# make one (conda images sometimes can't), fall back to virtualenv. We drive it
# by absolute path ($VENV/bin/python), so no 'activate' is ever needed.
if [ ! -x "$VENV/bin/python" ]; then
  if ! "$BASEPY" -m venv "$VENV" 2>/dev/null; then
    echo "[lantern-sd] venv module unavailable — using virtualenv instead"
    "$BASEPY" -m pip install --quiet --upgrade virtualenv
    "$BASEPY" -m virtualenv "$VENV"
  fi
fi
PY="$VENV/bin/python"

echo "[lantern-sd] installing torch + diffusers into the venv (first run pulls a"
echo "             few GB; it's cached on /workspace, so later runs are fast)…"
"$PY" -m pip install --upgrade pip >/dev/null
# All resolved together in a clean env, so diffusers and transformers land on a
# mutually-compatible pair (no base-image pins to fight).
"$PY" -m pip install torch diffusers transformers accelerate safetensors fastapi "uvicorn[standard]"

# Confirm the GPU is visible from inside the venv — you want cuda=True.
"$PY" - <<'PYEOF' || true
try:
    import torch, diffusers, transformers
    print(f"[lantern-sd] torch {torch.__version__} cuda={torch.cuda.is_available()} "
          f"| diffusers {diffusers.__version__} | transformers {transformers.__version__}")
except Exception as e:
    print(f"[lantern-sd] import check failed: {e}")
PYEOF

echo "[lantern-sd] fetching server script from $APP_URL/pod/pod_sd_server.py"
curl -fsSL "$APP_URL/pod/pod_sd_server.py" -o pod_sd_server.py

echo "[lantern-sd] starting on 0.0.0.0:$PORT (first request downloads the model once)"
exec env LANTERN_SD_PORT="$PORT" LANTERN_SD_MODEL="$MODEL" "$PY" pod_sd_server.py
