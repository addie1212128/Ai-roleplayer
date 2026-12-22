#!/usr/bin/env bash
# Pod resilience: keep LANTERN's GPU services alive on the RunPod box.
#
# Checks the three services the app depends on and (re)launches any that are
# down by re-running its setup one-liner:
#   - Ollama           (the 32B roleplay model)      :11434
#   - Chatterbox TTS   (cloned voices)               :5005
#   - Stable Diffusion (image generation)            :5006
#
# Run it in a loop (default) from a tmux/screen session or a systemd service on
# the pod, or once per minute from cron (WATCH=0).
#
# Env:
#   SITE   base URL that serves the pod scripts (default https://playlantern.world)
#   WATCH  1 = loop forever (default), 0 = check once and exit
#   EVERY  seconds between checks when looping (default 60)
set -uo pipefail

SITE="${SITE:-https://playlantern.world}"
WATCH="${WATCH:-1}"
EVERY="${EVERY:-60}"

up() { curl -fsS -m 5 "$1" >/dev/null 2>&1; }

check_once() {
  if ! up "http://127.0.0.1:11434/api/tags"; then
    echo "[$(date -Is)] Ollama down — starting 'ollama serve'"
    (ollama serve >/tmp/ollama.log 2>&1 &) || true
  fi
  if ! up "http://127.0.0.1:5005/health"; then
    echo "[$(date -Is)] TTS (:5005) down — re-running pod_tts_setup.sh"
    curl -fsS "$SITE/pod/pod_tts_setup.sh" | bash || true
  fi
  if ! up "http://127.0.0.1:5006/health"; then
    echo "[$(date -Is)] SD (:5006) down — re-running pod_sd_setup.sh"
    curl -fsS "$SITE/pod/pod_sd_setup.sh" | bash || true
  fi
}

if [ "$WATCH" = "1" ]; then
  echo "pod_watchdog: watching Ollama / TTS / SD every ${EVERY}s (SITE=$SITE)"
  while true; do check_once; sleep "$EVERY"; done
else
  check_once
fi
