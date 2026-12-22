#!/usr/bin/env bash
# LANTERN image generation (Stable Diffusion) — one-time setup + run, on the pod.
#
# Installs 🤗 diffusers + a matching transformers into an ISOLATED library folder
# on the pod's normal container disk (NOT /workspace), then puts that folder first
# on PYTHONPATH when running the server. That keeps SD's diffusers/transformers
# from colliding with the ones Chatterbox (TTS) pins (the FLAX_WEIGHTS_NAME clash)
# WITHOUT disturbing the base Python. torch is reused from the base image (its CUDA
# build already works), so nothing huge is re-downloaded.
#
# Why not a venv or /workspace? /workspace is mounted in a way that forbids the
# read-only chmod that venv / virtualenv / pip --target perform there ("Operation
# not permitted"). The container disk (/root) allows it; the big model cache still
# lives on /workspace (plain data files, which /workspace is fine with), so it
# persists across pod restarts.
#
# On the pod:
#     curl -s https://playlantern.world/pod/pod_sd_setup.sh | bash
#
# Overrides (env vars): LANTERN_APP_URL, LANTERN_SD_HOME (container-disk work dir),
# LANTERN_SD_CACHE (model cache, keep on /workspace), LANTERN_SD_PORT,
# LANTERN_SD_MODEL, LANTERN_SD_PYTHON.
set -euo pipefail

APP_URL="${LANTERN_APP_URL:-https://playlantern.world}"
WORK="${LANTERN_SD_HOME:-/root/lantern-sd}"              # container disk (chmod OK; re-made on restart)
LIBS="$WORK/libs"
CACHE="${LANTERN_SD_CACHE:-/workspace/lantern-sd-cache}" # model cache persists across restarts
PORT="${LANTERN_SD_PORT:-5006}"
PY="${LANTERN_SD_PYTHON:-python3}"
MODEL="${LANTERN_SD_MODEL:-stabilityai/sdxl-turbo}"

echo "[lantern-sd] setup: libs in $LIBS (isolated), model cache in $CACHE"
mkdir -p "$LIBS" "$CACHE"
cd "$WORK"

echo "[lantern-sd] installing diffusers + transformers into $LIBS (reusing the base"
echo "             image's CUDA torch; a few hundred MB, cached for next time)…"
# A clean, self-contained diffusers+transformers pair (and their deps) in $LIBS,
# resolved together so they're mutually compatible. torch is deliberately NOT
# installed here — it's picked up from the base Python at runtime via PYTHONPATH
# fall-through, so we use the GPU build that already works for the LLM/TTS.
"$PY" -m pip install --upgrade --ignore-installed --target="$LIBS" \
    diffusers transformers accelerate safetensors huggingface_hub fastapi "uvicorn[standard]"

# Confirm the isolated set imports and the GPU is visible (torch from base image).
PYTHONPATH="$LIBS" "$PY" - <<'PYEOF' || true
try:
    import torch, diffusers, transformers
    print(f"[lantern-sd] torch {torch.__version__} cuda={torch.cuda.is_available()} "
          f"| diffusers {diffusers.__version__} | transformers {transformers.__version__}")
except Exception as e:
    print(f"[lantern-sd] import check failed: {e}")
PYEOF

echo "[lantern-sd] fetching server script from $APP_URL/pod/pod_sd_server.py"
curl -fsSL "$APP_URL/pod/pod_sd_server.py" -o "$WORK/pod_sd_server.py"

echo "[lantern-sd] starting on 0.0.0.0:$PORT (first request downloads the model once)"
exec env PYTHONPATH="$LIBS" HF_HOME="$CACHE" \
    LANTERN_SD_PORT="$PORT" LANTERN_SD_MODEL="$MODEL" "$PY" "$WORK/pod_sd_server.py"
