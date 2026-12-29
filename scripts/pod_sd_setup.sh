#!/usr/bin/env bash
# LANTERN image generation (Stable Diffusion) — setup + run, on the pod.
#
# Installs 🤗 diffusers + transformers into an ISOLATED library folder on the
# pod's container disk (NOT /workspace), then puts that folder first on
# PYTHONPATH when running the server. That keeps SD's diffusers/transformers
# from colliding with the ones Chatterbox (TTS) pins in the base Python (the
# FLAX_WEIGHTS_NAME clash) WITHOUT disturbing the base Python. pip's --target
# mode resolves everything afresh, so the folder also gets its own torch + CUDA
# libraries (~3 GB; PyPI serves them in seconds). That install happens once per
# container: later starts find it and skip pip (LANTERN_SD_REINSTALL=1 redoes it).
#
# Why not a venv or /workspace? /workspace is mounted in a way that forbids the
# read-only chmod that venv / virtualenv / pip --target perform there ("Operation
# not permitted"), and it's a slow network volume. The container disk (/root) is
# fast but is wiped on a pod restart, so the model's persistent copy lives on
# /workspace and the server copies the files it loads onto the container disk at
# start-up (see pod_sd_server.py).
#
# On the pod (pod_watchdog.sh runs this for you):
#     curl -s https://playlantern.world/pod/pod_sd_setup.sh | bash
#
# Only one copy runs at a time: started again (by hand or by the watchdog) while
# the server is installing, loading or running, this exits straight away.
#
# Overrides (env vars): LANTERN_APP_URL, LANTERN_SD_HOME (container-disk work dir),
# LANTERN_SD_CACHE (model cache, keep on /workspace), LANTERN_SD_LOCAL (fast local
# copy of the model, "off" to load straight from the cache), LANTERN_SD_PORT,
# LANTERN_SD_MODEL, LANTERN_SD_PYTHON, LANTERN_SD_REINSTALL, LANTERN_POD_STATE,
# LANTERN_POD_PERSIST.
#
# Which model: Lykon/dreamshaper-xl-lightning unless LANTERN_SD_MODEL is set, or a
# model id is written in /workspace/lantern-pod/sd-model (kept across pod restarts).
# To go back to the older, faster SDXL-Turbo, then back to the default:
#     echo stabilityai/sdxl-turbo > /workspace/lantern-pod/sd-model
#     bash /root/lantern-pod/pod_watchdog.sh restart sd
#     rm /workspace/lantern-pod/sd-model; bash /root/lantern-pod/pod_watchdog.sh restart sd
set -euo pipefail

APP_URL="${LANTERN_APP_URL:-https://playlantern.world}"
WORK="${LANTERN_SD_HOME:-/root/lantern-sd}"              # container disk (chmod OK; re-made on restart)
LIBS="$WORK/libs"
CACHE="${LANTERN_SD_CACHE:-/workspace/lantern-sd-cache}" # model cache persists across restarts
LOCAL="${LANTERN_SD_LOCAL:-$WORK/models}"                # fast copy of the model files for loading
PORT="${LANTERN_SD_PORT:-5006}"
PY="${LANTERN_SD_PYTHON:-python3}"
STATE="${LANTERN_POD_STATE:-/root/lantern-pod}"
MODEL_FILE="${LANTERN_POD_PERSIST:-/workspace/lantern-pod}/sd-model"
MODEL="${LANTERN_SD_MODEL:-}"
if [ -z "$MODEL" ] && [ -s "$MODEL_FILE" ]; then
  # First line only, and only the characters a model id uses (org/name).
  MODEL="$(head -n 1 "$MODEL_FILE" | tr -cd 'A-Za-z0-9._/-')"
  [ -n "$MODEL" ] && echo "[lantern-sd] model from $MODEL_FILE: $MODEL"
fi
MODEL="${MODEL:-Lykon/dreamshaper-xl-lightning}"

# One copy at a time. The lock stays held by the server process (exec keeps fd 9).
mkdir -p "$STATE"
if command -v flock >/dev/null 2>&1; then
  exec 9>"$STATE/sd.lock"
  if ! flock -n 9; then
    echo "[lantern-sd] already running or starting — not starting a second copy"
    exit 0
  fi
fi

echo "[lantern-sd] setup: libs in $LIBS (isolated), model cache in $CACHE"
mkdir -p "$LIBS" "$CACHE"
cd "$WORK"

# A clean, self-contained diffusers+transformers set (and their deps) in $LIBS,
# resolved together so they're mutually compatible.
PKGS=(diffusers transformers accelerate safetensors huggingface_hub fastapi "uvicorn[standard]")
STAMP="$LIBS/.lantern-installed"
if [ "${LANTERN_SD_REINSTALL:-0}" != 1 ] && [ -f "$STAMP" ] && [ "$(cat "$STAMP")" = "${PKGS[*]}" ] \
   && [ -d "$LIBS/torch" ] && [ -d "$LIBS/diffusers" ] && [ -d "$LIBS/transformers" ]; then
  echo "[lantern-sd] libraries already installed in $LIBS — skipping pip"
else
  echo "[lantern-sd] installing diffusers + transformers (+ torch) into $LIBS — once per container…"
  rm -f "$STAMP"
  "$PY" -m pip install --upgrade --ignore-installed --target="$LIBS" "${PKGS[@]}"
  echo "${PKGS[*]}" > "$STAMP"
fi

# Confirm the isolated set imports and the GPU is visible.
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

echo "[lantern-sd] starting on 0.0.0.0:$PORT (it loads the model first, then answers)"
exec env PYTHONPATH="$LIBS" HF_HOME="$CACHE" LANTERN_SD_LOCAL="$LOCAL" \
    LANTERN_SD_PORT="$PORT" LANTERN_SD_MODEL="$MODEL" "$PY" "$WORK/pod_sd_server.py"
