#!/usr/bin/env bash
# LANTERN image generation (Stable Diffusion) — one-time setup + run, on the pod.
#
# Installs 🤗 diffusers into an ISOLATED library folder (pip --target) that we put
# first on PYTHONPATH, so its torch/diffusers/transformers shadow the base ones
# only for this server and can never collide with what Chatterbox (TTS) and
# Ollama rely on. (Sharing the base Python caused a diffusers↔transformers clash
# — the FLAX_WEIGHTS_NAME import error.) No venv: /workspace is a filesystem that
# won't allow the read-only chmod venv/virtualenv need. Everything is cached on
# /workspace and survives pod restarts.
#
# On the pod:
#     curl -s https://playlantern.world/pod/pod_sd_setup.sh | bash
#
# Overrides (env vars): LANTERN_APP_URL, LANTERN_SD_HOME, LANTERN_SD_PORT,
# LANTERN_SD_MODEL, LANTERN_SD_PYTHON.
set -euo pipefail

APP_URL="${LANTERN_APP_URL:-https://playlantern.world}"
WORK="${LANTERN_SD_HOME:-/workspace/lantern-sd}"
LIBS="$WORK/libs"
PORT="${LANTERN_SD_PORT:-5006}"
PY="${LANTERN_SD_PYTHON:-python3}"
MODEL="${LANTERN_SD_MODEL:-stabilityai/sdxl-turbo}"

echo "[lantern-sd] setup in $WORK — isolated via pip --target (no venv, base Python untouched)"
mkdir -p "$LIBS"
cd "$WORK"

echo "[lantern-sd] installing torch + diffusers into $LIBS (first run pulls a few GB;"
echo "             it's cached on /workspace, so later runs are fast)…"
# --ignore-installed pulls a COMPLETE, self-contained dependency tree into $LIBS,
# so nothing is borrowed from the base Python at runtime. Resolved together in a
# clean target, diffusers + transformers land on a mutually-compatible pair.
"$PY" -m pip install --upgrade --ignore-installed --target="$LIBS" \
    torch diffusers transformers accelerate safetensors fastapi "uvicorn[standard]"

# Confirm the isolated set imports and sees the GPU (PYTHONPATH makes $LIBS win).
PYTHONPATH="$LIBS" "$PY" - <<'PYEOF' || true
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
exec env PYTHONPATH="$LIBS" LANTERN_SD_PORT="$PORT" LANTERN_SD_MODEL="$MODEL" "$PY" pod_sd_server.py
