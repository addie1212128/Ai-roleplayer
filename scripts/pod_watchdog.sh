#!/usr/bin/env bash
# LANTERN pod watchdog — keeps the GPU services alive on the RunPod box.
#
# Watches the three services the app reaches over Tailscale and (re)starts any
# that are down:
#   - Ollama           (the 32B roleplay model)  :11434   `ollama serve`
#   - Chatterbox TTS   (cloned voices)           :5005    pod_tts_setup.sh
#   - Stable Diffusion (images)                  :5006    pod_sd_setup.sh
#
# Start it once. It detaches, so closing the terminal is fine:
#     curl -fsS https://playlantern.world/pod/pod_watchdog.sh | bash
# From then on the pod starts it by itself every time it boots: it keeps a copy of
# itself on /workspace and adds a line to /post_start.sh, which RunPod's images run
# at start-up (`status` says whether this pod does). Running the line again
# restarts the watchdog on the latest version; the services keep running. Any time:
#     bash /root/lantern-pod/pod_watchdog.sh status        what's up, what's still starting
#     bash /root/lantern-pod/pod_watchdog.sh restart sd    restart one service (sd | tts | ollama | all)
#     bash /root/lantern-pod/pod_watchdog.sh stop          stop watching (the services keep running)
#
# How it behaves:
#   - Services start in the background, so one slow start never holds up the others.
#   - A service that is still installing or loading (the image model takes minutes)
#     is left alone. Only one copy of each ever runs: the setup scripts hold a lock.
#   - A service that was up and then stops answering for HANG_CHECKS checks in a row
#     is restarted. One that crashes while starting is retried after a growing pause
#     (1, 2, 4… up to 15 minutes), so a broken install doesn't loop every minute.
#   - Ollama is restarted with the OLLAMA_* settings it was last seen running with
#     (saved on /workspace, so they survive a pod restart).
#   - Tailscale (how the site reaches all three) is started too when it isn't
#     running: RunPod has no systemd, so after a pod restart nothing else does.
#     Its identity is kept on /workspace (copied from /var/lib/tailscale the first
#     time), so the pod rejoins with the same name and address.
#   - A container that comes back blank (the pod was stopped and started again)
#     has lost what was installed outside /workspace. Tailscale and Ollama are
#     reinstalled then, if they ran here before (their identity / settings are
#     on /workspace), so the pod rejoins with the same address and models folder.
#   - Logs: /root/lantern-pod/logs/ (watchdog.log, ollama.log, tts.log, sd.log).
#
# Env:
#   SITE                base URL serving the pod scripts (default https://playlantern.world)
#   EVERY               seconds between checks (default 60)
#   HANG_CHECKS         failed checks in a row before a hung service is restarted (default 3)
#   SERVICES            which to watch (default "ollama tts sd")
#   LANTERN_POD_STATE   state + logs (default /root/lantern-pod, on the container disk)
#   LANTERN_TTS_PORT, LANTERN_SD_PORT, LANTERN_OLLAMA_URL   where to check each service
#   LANTERN_TAILSCALE=0 leave Tailscale alone
#   TS_AUTHKEY          a Tailscale auth key, used only if the pod has no identity to rejoin with
#   TS_HOSTNAME         its name on the tailnet when it signs in again (default lantern-pod)
#   WATCH=0             same as `once`: a single check pass, e.g. from cron
#   LANTERN_BOOT=0      don't set up starting by itself at boot
#   LANTERN_REINSTALL=0 never reinstall a missing Tailscale / Ollama
set -uo pipefail

SITE="${SITE:-${LANTERN_APP_URL:-https://playlantern.world}}"
SITE="${SITE%/}"
export LANTERN_APP_URL="${LANTERN_APP_URL:-$SITE}"   # where the setup scripts fetch the servers
EVERY="${EVERY:-60}"
HANG_CHECKS="${HANG_CHECKS:-3}"
BACKOFF="${BACKOFF:-60}"
SERVICES="${SERVICES:-ollama tts sd}"
_known=""
for _s in $SERVICES; do
  case $_s in ollama|tts|sd) _known="$_known $_s" ;; *) echo "pod_watchdog: unknown service '$_s' ignored" >&2 ;; esac
done
SERVICES="${_known# }"
STATE="${LANTERN_POD_STATE:-/root/lantern-pod}"
export LANTERN_POD_STATE="$STATE"                     # the setup scripts keep their run locks here
LOGS="$STATE/logs"
SELF="$STATE/pod_watchdog.sh"
TTS_PORT="${LANTERN_TTS_PORT:-5005}"
SD_PORT="${LANTERN_SD_PORT:-5006}"
OLLAMA_URL="${LANTERN_OLLAMA_URL:-http://127.0.0.1:11434}"
if [ -n "${LANTERN_POD_PERSIST:-}" ]; then
  PERSIST="$LANTERN_POD_PERSIST"
elif [ -d /workspace ] && [ -w /workspace ]; then
  PERSIST=/workspace/lantern-pod                      # survives pod restarts
else
  PERSIST="$STATE"
fi
TS_ON="${LANTERN_TAILSCALE:-1}"
TS_STATE="${LANTERN_TS_STATE:-$PERSIST/tailscale/tailscaled.state}"        # survives pod restarts
TS_OLD_STATE="${LANTERN_TS_OLD_STATE:-/var/lib/tailscale/tailscaled.state}" # where a hand-started one keeps it
TS_HOSTNAME="${TS_HOSTNAME:-lantern-pod}"
BOOT_ON="${LANTERN_BOOT:-1}"
BOOT_HOOK="${LANTERN_BOOT_HOOK:-/post_start.sh}"     # RunPod's /start.sh runs this when the pod starts
START_SH="${LANTERN_START_SH:-/start.sh}"
SAVED="$PERSIST/pod_watchdog.sh"                     # the copy the pod starts at boot (survives restarts)
HOOK_BEGIN="# >>> LANTERN pod watchdog >>>"
HOOK_END="# <<< LANTERN pod watchdog <<<"
REINSTALL_ON="${LANTERN_REINSTALL:-1}"
REINSTALL_EVERY=1800                                 # seconds between reinstall tries

mkdir -p "$STATE" "$LOGS" 2>/dev/null

now()  { date +%s; }
ts()   { date '+%Y-%m-%d %H:%M:%S'; }
log()  { echo "[$(ts)] $*"; }
have() { command -v "$1" >/dev/null 2>&1; }
get()  { local v; v=$(cat "$STATE/$1" 2>/dev/null) || v=""; echo "${v:-${2:-}}"; }
put()  { printf '%s\n' "$2" > "$STATE/$1"; }
up()   { curl -fsS -m "${CHECK_TIMEOUT:-5}" -o /dev/null "$1" 2>/dev/null; }

svc_label()   { case $1 in ollama) echo "Ollama (chat)";; tts) echo "Voices (TTS)";; sd) echo "Images (SD)";; esac; }
svc_setup()   { case $1 in tts) echo pod_tts_setup.sh;; sd) echo pod_sd_setup.sh;; esac; }
svc_pattern() { case $1 in ollama) echo "ollama serve";; tts) echo pod_tts_server.py;; sd) echo pod_sd_server.py;; esac; }
svc_marker()  { case $1 in ollama) echo ollama;; *) svc_setup "$1";; esac; }
svc_url() {
  case $1 in
    ollama) echo "$OLLAMA_URL/api/tags";;
    tts)    echo "http://127.0.0.1:$TTS_PORT/health";;
    sd)     echo "http://127.0.0.1:$SD_PORT/health";;
  esac
}

# True if <pid> is alive and its command line contains <text> (guards against a
# recycled pid that now belongs to something else).
pid_is() {
  [ -n "$1" ] && [ "$1" != "?" ] && kill -0 "$1" 2>/dev/null || return 1
  grep -qF -- "$2" <<< "$(tr '\0' ' ' < "/proc/$1/cmdline" 2>/dev/null)"
}

# True if some process holds the flock on <file> (a setup script that is
# installing, loading or running its server keeps it for as long as it lives).
lock_held() {
  [ -e "$1" ] && have flock || return 1
  flock -n -E 99 "$1" true 2>/dev/null
  [ $? -eq 99 ]
}

# Pids of the service's own processes: the command line must mention it AND the
# process must be the real program (ollama, or python for TTS / SD). That keeps
# shells or a tmux server whose command line merely says "ollama serve" safe.
svc_pids() {
  local name=$1 p comm
  for p in $(pgrep -f "$(svc_pattern "$name")" 2>/dev/null); do
    comm=$(cat "/proc/$p/comm" 2>/dev/null) || continue
    case "$name:$comm" in
      ollama:ollama|tts:python*|sd:python*) echo "$p" ;;
    esac
  done
}

# Prints the pid of a running copy of service <name> ("?" when one holds the
# run lock but its pid is unknown, e.g. it's still in pip). Fails if none.
svc_alive() {
  local name=$1 pid
  pid=$(get "$name.pid")
  if pid_is "$pid" "$(svc_marker "$name")"; then echo "$pid"; return 0; fi
  pid=$(svc_pids "$name" | head -n1)
  if [ -n "$pid" ]; then echo "$pid"; return 0; fi
  if [ "$name" != ollama ] && lock_held "$STATE/$name.lock"; then echo "?"; return 0; fi
  return 1
}

rotate() { [ -f "$1" ] && [ "$(stat -c %s "$1" 2>/dev/null || echo 0)" -gt 20000000 ] && mv -f "$1" "$1.old"; return 0; }

# Start TTS / SD by running their setup script from the site, in the background,
# in its own session (so it outlives this shell and can be stopped as a group).
# 8>&- keeps the watchdog's own lock out of the long-running service.
launch() {
  local name=$1 setup log
  setup=$(svc_setup "$name"); log="$LOGS/$name.log"
  rotate "$log"
  log "$(svc_label "$name"): starting it (log: $log)"
  echo "===== $(ts) started by the watchdog: $SITE/pod/$setup" >> "$log"
  if have setsid; then
    setsid bash -c 'curl -fsS "$1" | bash' _ "$SITE/pod/$setup" >> "$log" 2>&1 < /dev/null 8>&- &
  else
    nohup bash -c 'curl -fsS "$1" | bash' _ "$SITE/pod/$setup" >> "$log" 2>&1 < /dev/null 8>&- &
  fi
  put "$name.pid" "$!"; put "$name.since" "$(now)"; put "$name.state" starting
  put "$name.fails" 0; put "$name.noted" "$(now)"
}

# Save the OLLAMA_* settings of the running server, so a restart (even after a
# pod restart) brings it back the same way: same models folder, same host/port.
remember_ollama_env() {
  local pid; pid=$(svc_pids ollama | head -n1)
  [ -n "$pid" ] && [ "$pid" != "$(get ollama.envpid)" ] && [ -r "/proc/$pid/environ" ] || return 0
  mkdir -p "$PERSIST" 2>/dev/null
  { tr '\0' '\n' < "/proc/$pid/environ" | grep -E '^OLLAMA_[A-Z0-9_]+=' || true; } \
    > "$PERSIST/ollama.env.tmp" 2>/dev/null && mv -f "$PERSIST/ollama.env.tmp" "$PERSIST/ollama.env"
  put ollama.envpid "$pid"
}

start_ollama() {
  local log="$LOGS/ollama.log" envf="$PERSIST/ollama.env"
  rotate "$log"
  log "Ollama (chat): starting 'ollama serve' (log: $log)"
  (
    # Settings this shell already has win; the saved ones fill the gaps.
    if [ -f "$envf" ]; then
      while IFS= read -r line; do
        name=${line%%=*}
        [[ "$name" =~ ^OLLAMA_[A-Z0-9_]+$ ]] || continue
        # shellcheck disable=SC2163  # exporting the NAME=value pair itself
        [ -n "${!name+x}" ] || export "$line"
      done < "$envf"
    fi
    export OLLAMA_HOST="${OLLAMA_HOST:-0.0.0.0:11434}"   # reachable over Tailscale
    if have setsid; then exec setsid ollama serve >> "$log" 2>&1 < /dev/null 8>&-
    else exec nohup ollama serve >> "$log" 2>&1 < /dev/null 8>&-; fi
  ) &
  put ollama.pid "$!"; put ollama.since "$(now)"; put ollama.state starting
  put ollama.fails 0; put ollama.noted "$(now)"
}

start_svc() { if [ "$1" = ollama ]; then start_ollama; else launch "$1"; fi; }

# Stop every copy of a service: TERM, up to 20 s to exit, then KILL. Only our own
# launch's process group and the service's real processes (svc_pids) are touched.
kill_svc() {
  local name=$1 pid p _
  [ -n "$(svc_pattern "$name")" ] || return 1
  pid=$(get "$name.pid")
  pid_is "$pid" "$(svc_marker "$name")" || pid=""
  if [ -n "$pid" ]; then kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null; fi
  for p in $(svc_pids "$name"); do kill -TERM "$p" 2>/dev/null; done
  for _ in $(seq 1 20); do
    if [ -z "$(svc_pids "$name")" ] && ! { [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; }; then break; fi
    sleep 1
  done
  if [ -n "$pid" ]; then kill -KILL -- "-$pid" 2>/dev/null || kill -KILL "$pid" 2>/dev/null; fi
  for p in $(svc_pids "$name"); do kill -KILL "$p" 2>/dev/null; done
  if [ "$name" = ollama ]; then
    # A killed Ollama can leave its model runner holding the GPU.
    for p in $(pgrep -x ollama 2>/dev/null); do pid_is "$p" runner && kill -KILL "$p" 2>/dev/null; done
  fi
  rm -f "$STATE/$name.pid"
  sleep 1
}

# Seconds to wait before retry number <n> after crashes: BACKOFF, x2 each time, max 15 min.
backoff_for() {
  local n=$1 w=$BACKOFF i=1
  while [ "$i" -lt "$n" ] && [ "$w" -lt 900 ]; do w=$(( w * 2 )); i=$(( i + 1 )); done
  [ "$w" -gt 900 ] && w=900
  echo "$w"
}

check_svc() {
  local name=$1 label url state pid t since f c w
  label=$(svc_label "$name"); url=$(svc_url "$name"); state=$(get "$name.state"); t=$(now)
  if [ "$name" = ollama ] && ! have ollama; then
    [ "$state" = absent ] || { log "$label: 'ollama' isn't installed here — not watching it"; put ollama.state absent; }
    return
  fi

  if up "$url"; then
    [ "$state" = up ] || log "$label: up"
    put "$name.state" up; put "$name.fails" 0; put "$name.crashes" 0
    if [ "$name" = ollama ]; then remember_ollama_env; fi
    return
  fi

  if pid=$(svc_alive "$name"); then
    if [ "$state" = up ]; then
      # It was answering and now isn't: hung (or briefly busy). A few chances, then restart.
      f=$(( $(get "$name.fails" 0) + 1 )); put "$name.fails" "$f"
      if [ "$f" -lt "$HANG_CHECKS" ]; then log "$label: not answering ($f/$HANG_CHECKS)"; return; fi
      log "$label: stopped answering for $f checks in a row — restarting it"
      kill_svc "$name"
      start_svc "$name"
      return
    fi
    # Still installing or loading: leave it be, and say so every 5 minutes.
    if [ "$state" != starting ]; then put "$name.state" starting; put "$name.since" "$t"; put "$name.noted" "$t"; fi
    since=$(get "$name.since" "$t")
    if [ $(( t - $(get "$name.noted" 0) )) -ge 300 ]; then
      put "$name.noted" "$t"
      log "$label: still starting ($(( (t - since) / 60 )) min so far, pid $pid)"
    fi
    return
  fi

  # Nothing running.
  case "$state" in
    starting)
      c=$(( $(get "$name.crashes" 0) + 1 )); w=$(backoff_for "$c")
      put "$name.crashes" "$c"; put "$name.next" $(( t + w )); put "$name.state" crashed
      log "$label: exited before it came up (try $c) — trying again in ${w}s; see $LOGS/$name.log"
      return ;;
    crashed)
      [ "$t" -ge "$(get "$name.next" 0)" ] || return ;;
    up)
      log "$label: went down" ;;
  esac
  start_svc "$name"
}

# --- Tailscale: the way the site reaches these services -----------------------------
ts_installed() { have tailscale && have tailscaled; }
ts_backend() {   # Running, NeedsLogin, Starting, Stopped… ("" = no daemon answering)
  tailscale status --json 2>/dev/null | grep -o '"BackendState": *"[A-Za-z]*"' | head -n1 \
    | grep -o '"[A-Za-z]*"$' | tr -d '"'
}
# Copy the identity whole (temp file, then rename), so it's never half-written.
# chmod is best effort: RunPod's /workspace volume ignores Unix permissions.
ts_save_identity() {
  mkdir -p "$(dirname "$TS_STATE")" || return 1
  cp "$TS_OLD_STATE" "$TS_STATE.tmp" 2>/dev/null && mv -f "$TS_STATE.tmp" "$TS_STATE" || { rm -f "$TS_STATE.tmp"; return 1; }
  chmod 600 "$TS_STATE" 2>/dev/null
  return 0
}
check_tailscale() {
  [ "$TS_ON" = 0 ] && return 0
  ts_installed || return 0
  if [ -n "$(ts_backend)" ] || pgrep -x tailscaled >/dev/null 2>&1; then
    # Running (never start a second daemon on the same identity). Keep a fresh copy of
    # a hand-started daemon's identity on /workspace for the next pod restart.
    if [ -f "$TS_OLD_STATE" ] && [ "$TS_OLD_STATE" != "$TS_STATE" ] && [ "$TS_OLD_STATE" -nt "$TS_STATE" ]; then
      ts_save_identity && log "Tailscale: kept a copy of its identity in $TS_STATE"
    fi
    return 0
  fi
  mkdir -p "$(dirname "$TS_STATE")"
  if [ ! -f "$TS_STATE" ] && [ -f "$TS_OLD_STATE" ]; then ts_save_identity; fi
  log "Tailscale: not running — starting it (identity: $TS_STATE, log: $LOGS/tailscale.log)"
  if have setsid; then setsid tailscaled --tun=userspace-networking --state="$TS_STATE" >> "$LOGS/tailscale.log" 2>&1 < /dev/null 8>&- &
  else nohup tailscaled --tun=userspace-networking --state="$TS_STATE" >> "$LOGS/tailscale.log" 2>&1 < /dev/null 8>&- & fi
  # With an identity it rejoins by itself. Without one it needs signing in once.
  if [ -n "${TS_AUTHKEY:-}" ] && [ ! -s "$TS_STATE" ]; then
    sleep 3
    tailscale up --authkey="$TS_AUTHKEY" --hostname="$TS_HOSTNAME" >> "$LOGS/tailscale.log" 2>&1 \
      || log "Tailscale: signing in with TS_AUTHKEY failed (see $LOGS/tailscale.log)"
  fi
}

# --- A blank container (the pod was stopped and started again) ---------------------
# Programs installed outside /workspace are gone then. Put back the two the site
# needs, but only where they ran before (their identity / settings are saved on
# /workspace), in the background, and at most once every 30 minutes.
reinstall_started() {   # seconds since the last reinstall try of <name> ("" = none)
  local last; last=$(cat "$STATE/$1.reinstall" 2>/dev/null) || return 1
  [[ "$last" =~ ^[0-9]+$ ]] || return 1
  echo $(( $(now) - last ))
}
reinstall() {   # <name> <installer url>
  local name=$1 url=$2 ago
  if ago=$(reinstall_started "$name") && [ "$ago" -lt "$REINSTALL_EVERY" ]; then return 0; fi
  now > "$STATE/$name.reinstall"
  log "$name isn't installed in this container (a fresh one?) — reinstalling it (log: $LOGS/install-$name.log)"
  if have setsid; then setsid bash -c 'curl -fsSL "$1" | sh' _ "$url" >> "$LOGS/install-$name.log" 2>&1 < /dev/null 8>&- &
  else nohup bash -c 'curl -fsSL "$1" | sh' _ "$url" >> "$LOGS/install-$name.log" 2>&1 < /dev/null 8>&- & fi
}
ensure_tools() {
  [ "$REINSTALL_ON" = 0 ] && return 0
  if [ "$TS_ON" != 0 ] && ! ts_installed && [ -s "$TS_STATE" ]; then
    reinstall tailscale "${LANTERN_TS_INSTALLER:-https://tailscale.com/install.sh}"
  fi
  case " $SERVICES " in
    *" ollama "*) if ! have ollama && [ -f "$PERSIST/ollama.env" ]; then
                    reinstall ollama "${LANTERN_OLLAMA_INSTALLER:-https://ollama.com/install.sh}"
                  fi ;;
  esac
}
# " — reinstalling (…)" for status, while a reinstall of <name> is recent.
reinstall_note() {
  local ago
  ago=$(reinstall_started "$1") && [ "$ago" -lt "$REINSTALL_EVERY" ] || return 0
  printf ' — reinstalling (started %s min ago, log: %s)' "$(( ago / 60 ))" "$LOGS/install-$1.log"
}

# --- Coming back by itself after a pod restart ---------------------------------------
# A copy of this script lives on /workspace, and the pod's start-up hook runs it with
# `boot`. RunPod's images run /post_start.sh from their /start.sh; the hook file sits
# on the container disk, which an ordinary restart keeps.
save_copy() {
  [ "$SAVED" = "$SELF" ] && return 0
  mkdir -p "$(dirname "$SAVED")" 2>/dev/null || return 0
  { cp -f "$SELF" "$SAVED.tmp" && mv -f "$SAVED.tmp" "$SAVED"; } 2>/dev/null || rm -f "$SAVED.tmp"
}
boot_line() {
  printf '[ -f %q ] && nohup bash %q boot >> %q 2>&1 < /dev/null &\n' \
    "$SAVED" "$SAVED" "$(dirname "$SAVED")/boot.log"
}
hook_installed()    { [ -f "$BOOT_HOOK" ] && grep -qxF -- "$HOOK_BEGIN" "$BOOT_HOOK"; }
hook_runs_at_boot() { [ -f "$START_SH" ] && grep -qF -- "$(basename "$BOOT_HOOK")" "$START_SH"; }
# Write our block into the hook file, keeping everything else in it; one block only.
install_boot_hook() {
  [ "$BOOT_ON" = 0 ] && return 0
  local tmp="$BOOT_HOOK.lantern.tmp"
  {
    if [ -s "$BOOT_HOOK" ]; then
      awk -v b="$HOOK_BEGIN" -v e="$HOOK_END" '$0==b{skip=1;next} $0==e{skip=0;next} !skip' "$BOOT_HOOK"
    else
      echo '#!/bin/bash'
    fi
    echo "$HOOK_BEGIN"
    echo "# Brings back Tailscale, Ollama, voices and images when the pod starts (added by pod_watchdog.sh)."
    boot_line
    echo "$HOOK_END"
  } > "$tmp" 2>/dev/null && mv -f "$tmp" "$BOOT_HOOK" || { rm -f "$tmp"; return 1; }
  chmod +x "$BOOT_HOOK" 2>/dev/null
  return 0
}

check_all() { local name; ensure_tools; check_tailscale; for name in $SERVICES; do check_svc "$name"; done; }

last_line() {
  [ -f "$1" ] || return 0
  tail -c 3000 "$1" | tr -d '\000' | tr '\r' '\n' | sed 's/\x1b\[[0-9;]*[A-Za-z]//g' \
    | grep -a -v '^[[:space:]]*$' | tail -n1 | cut -c1-110
}

watchdog_pid() {  # pid of the running watch loop; fails if there is none
  local pid; pid=$(get watchdog.pid)
  if have flock; then
    lock_held "$STATE/watchdog.lock" || return 1
    echo "${pid:-?}"; return 0
  fi
  pid_is "$pid" pod_watchdog.sh && echo "$pid"
}

cmd_status() {
  local name label pid since state wait_s
  echo "LANTERN pod services:"
  for name in $SERVICES; do
    label=$(svc_label "$name"); state=$(get "$name.state")
    if [ "$name" = ollama ] && ! have ollama; then
      printf '  %-14s not installed here%s\n' "$label" "$(reinstall_note ollama)"
    elif up "$(svc_url "$name")"; then
      printf '  %-14s up\n' "$label"
    elif pid=$(svc_alive "$name"); then
      if [ "$state" = up ]; then
        printf '  %-14s not answering (%s failed checks; restarts after %s)\n' "$label" "$(get "$name.fails" 0)" "$HANG_CHECKS"
      else
        since=$(get "$name.since")
        printf '  %-14s starting%s — %s\n' "$label" \
          "${since:+ ($(( ($(now) - since) / 60 )) min)}" "$(last_line "$LOGS/$name.log")"
      fi
    elif [ "$state" = crashed ]; then
      wait_s=$(( $(get "$name.next" 0) - $(now) )); [ "$wait_s" -lt 0 ] && wait_s=0
      printf '  %-14s crashed while starting — next try in %ss (see %s)\n' "$label" "$wait_s" "$LOGS/$name.log"
    else
      printf '  %-14s down\n' "$label"
    fi
  done
  if [ "$TS_ON" != 0 ]; then
    if ! ts_installed; then printf '  %-14s not installed here%s\n' "Tailscale" "$(reinstall_note tailscale)"
    else
      case "$(ts_backend)" in
        Running)    printf '  %-14s connected (%s)\n' "Tailscale" "$(tailscale ip -4 2>/dev/null | head -n1)" ;;
        NeedsLogin) printf '  %-14s signed out — run:  tailscale up --hostname=%s\n' "Tailscale" "$TS_HOSTNAME" ;;
        "")         printf '  %-14s not running (the watchdog starts it)\n' "Tailscale" ;;
        *)          printf '  %-14s %s\n' "Tailscale" "$(ts_backend)" ;;
      esac
    fi
  fi
  if pid=$(watchdog_pid); then
    echo "Watchdog: running (pid $pid, checks every ${EVERY}s). Log: $LOGS/watchdog.log"
  else
    echo "Watchdog: not running. Start it with:  curl -fsS $SITE/pod/pod_watchdog.sh | bash"
  fi
  if [ "$BOOT_ON" = 0 ]; then
    echo "Pod restart: run the one-liner again afterwards (starting at boot is off: LANTERN_BOOT=0)"
  elif hook_installed && hook_runs_at_boot; then
    echo "Pod restart: comes back by itself (the pod runs $BOOT_HOOK when it starts)"
  elif hook_installed; then
    echo "Pod restart: run the one-liner again afterwards ($START_SH doesn't run $BOOT_HOOK on this pod)"
  else
    echo "Pod restart: run the one-liner again afterwards (doing that also sets up starting by itself)"
  fi
}

cmd_stop() {
  local pid _
  if ! pid=$(watchdog_pid); then [ "${1:-}" = quiet ] || echo "The watchdog isn't running."; return 0; fi
  [ "$pid" != "?" ] && kill -TERM "$pid" 2>/dev/null
  for _ in $(seq 1 10); do watchdog_pid >/dev/null || break; sleep 1; done
  [ "${1:-}" = quiet ] || echo "Watchdog stopped. The services keep running."
}

cmd_run() {
  if have flock; then
    exec 8>"$STATE/watchdog.lock"
    flock -n 8 || { log "another watchdog is already running — exiting"; exit 0; }
  fi
  echo $$ > "$STATE/watchdog.pid"
  local nap=""
  trap 'log "watchdog stopping"; [ -n "$nap" ] && kill "$nap" 2>/dev/null; rm -f "$STATE/watchdog.pid"; exit 0' TERM INT
  log "watchdog started: checking $SERVICES every ${EVERY}s (scripts from $SITE)"
  while true; do
    check_all
    sleep "$EVERY" 8>&- & nap=$!   # 8>&-: a stray sleep must never hold the watchdog lock
    wait "$nap"
  done
}

cmd_start() {
  local src="${BASH_SOURCE[0]:-}" _
  if [ -n "$src" ] && [ -f "$src" ]; then
    [ "$(readlink -f "$src")" = "$(readlink -f "$SELF" 2>/dev/null)" ] || cp -f "$src" "$SELF"
  elif ! { curl -fsS "$SITE/pod/pod_watchdog.sh" -o "$SELF.tmp" && mv -f "$SELF.tmp" "$SELF"; }; then
    echo "Couldn't download the watchdog from $SITE/pod/pod_watchdog.sh"; return 1
  fi
  chmod +x "$SELF" 2>/dev/null   # so "$SELF status" works as well as "bash $SELF status"
  save_copy
  install_boot_hook || echo "(Couldn't write $BOOT_HOOK: after a pod restart, run the one-liner again.)"
  cmd_stop quiet
  if have setsid; then setsid bash "$SELF" run >> "$LOGS/watchdog.log" 2>&1 < /dev/null &
  else nohup bash "$SELF" run >> "$LOGS/watchdog.log" 2>&1 < /dev/null & fi
  for _ in 1 2 3 4 5 6 7 8 9 10; do sleep 1; watchdog_pid >/dev/null && break; done
  sleep 2   # let the first pass kick off whatever is down
  echo "The LANTERN watchdog is running in the background (checks every ${EVERY}s)."
  echo
  cmd_status
  echo
  echo "Check on it any time:   bash $SELF status"
}

# Run by the start-up hook when the pod boots: the latest watchdog from the site
# (checked to be a whole script), or else the copy saved on /workspace.
cmd_boot() {
  local new="$STATE/pod_watchdog.latest.sh"
  log "the pod started — starting the LANTERN watchdog"
  if curl -fsS -m 30 --retry "${LANTERN_BOOT_RETRIES:-6}" --retry-delay 5 --retry-connrefused \
       "$SITE/pod/pod_watchdog.sh" -o "$new" 2>/dev/null \
     && bash -n "$new" 2>/dev/null; then
    exec bash "$new" start
  fi
  log "couldn't get the latest watchdog from $SITE — starting the saved copy"
  cmd_start
}

cmd_restart() {
  local names name
  case "${1:-}" in
    sd|images|image)  names=sd ;;
    tts|voice|voices) names=tts ;;
    ollama|chat|llm)  names=ollama ;;
    all)              names="$SERVICES" ;;
    *) echo "Usage: bash $SELF restart sd|tts|ollama|all"; return 1 ;;
  esac
  for name in $names; do
    if [ "$name" = ollama ] && ! have ollama; then echo "'ollama' isn't installed here."; continue; fi
    log "$(svc_label "$name"): restarting it (by hand)" >> "$LOGS/watchdog.log"
    echo "Restarting $(svc_label "$name")…"
    kill_svc "$name"
    put "$name.crashes" 0
    # The watch loop may have noticed it go down and started it already.
    if svc_alive "$name" >/dev/null; then echo "$(svc_label "$name"): starting it"; else start_svc "$name"; fi
  done
  echo "Check progress with:   bash $SELF status"
}

cmd="${1:-}"
if [ -z "$cmd" ]; then
  if [ "${WATCH:-1}" = 0 ]; then cmd=once; else cmd=start; fi
fi
case "$cmd" in
  start)   cmd_start ;;
  boot)    cmd_boot ;;
  run)     cmd_run ;;
  once)
    if have flock; then
      exec 8>"$STATE/watchdog.lock"
      flock -n 8 || { echo "The watchdog loop is running and doing the checks."; exit 0; }
    fi
    check_all ;;
  status)  cmd_status ;;
  stop)    cmd_stop ;;
  restart) cmd_restart "${2:-}" ;;
  *) echo "Usage: bash pod_watchdog.sh [start|status|restart sd|tts|ollama|all|stop|boot|run|once]"; exit 1 ;;
esac
