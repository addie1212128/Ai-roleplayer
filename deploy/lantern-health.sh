#!/usr/bin/env bash
# LANTERN health check: restarts the app when it stops answering.
#
# The app can freeze while its process keeps running. The site then answers 502
# and systemd never notices, because nothing exited. A systemd timer runs this
# every minute. When the app doesn't answer twice in a row, it first has the app
# write every thread's stack to its log (SIGUSR1, see app/main.py), so the cause
# can be found afterwards, then kills and restarts it.
#
# Install once, as root, from /opt/lantern:
#   install -m 755 deploy/lantern-health.sh /usr/local/sbin/lantern-health
#   cp deploy/lantern-health.service deploy/lantern-health.timer /etc/systemd/system/
#   systemctl daemon-reload && systemctl enable --now lantern-health.timer
# Afterwards:
#   journalctl -t lantern-health                          every restart it made
#   journalctl -u lantern | grep -B2 -A30 'most recent call first'   where it was stuck
#
# Env (all optional): LANTERN_UNIT (lantern), LANTERN_HEALTH_URL
# (http://127.0.0.1:8000/), LANTERN_HEALTH_RETRY seconds before the second try (20),
# LANTERN_HEALTH_GRACE seconds a freshly started app is left alone (90).
set -uo pipefail

UNIT="${LANTERN_UNIT:-lantern}"
URL="${LANTERN_HEALTH_URL:-http://127.0.0.1:8000/}"
RETRY="${LANTERN_HEALTH_RETRY:-20}"
GRACE="${LANTERN_HEALTH_GRACE:-90}"

answers() { curl -fsS -o /dev/null -m 10 "$URL" >/dev/null 2>&1; }

# Stopped on purpose, or failed and waiting to restart: that's systemd's job.
systemctl is-active --quiet "$UNIT" || exit 0

# When the app last started, in seconds since 1970 (systemd 248+ prints @seconds;
# older ones print a date, which GNU date reads).
started_at() {
  local t
  t=$(systemctl show --timestamp=unix -p ActiveEnterTimestamp --value "$UNIT" 2>/dev/null) || t=""
  case "$t" in
    @*) echo "${t#@}" ;;
    *)  t=$(systemctl show -p ActiveEnterTimestamp --value "$UNIT" 2>/dev/null || true)
        [ -n "$t" ] && date -d "$t" +%s 2>/dev/null ;;
  esac
}

# Just (re)started, e.g. by a deploy: give it time to come up.
s=$(started_at || true)
if [ -n "$s" ] && [ "$s" -gt 0 ] 2>/dev/null && [ $(( $(date +%s) - s )) -lt "$GRACE" ]; then
  exit 0
fi

answers && exit 0
sleep "$RETRY"
systemctl is-active --quiet "$UNIT" || exit 0     # stopped or restarted meanwhile
answers && exit 0

pid=$(systemctl show -p MainPID --value "$UNIT" 2>/dev/null || true)
# What state it's in: still listening (and how many connections wait to be taken),
# and how many files it has open. Then its stacks: where its code is.
port=${URL#*://}; port=${port#*:}; port=${port%%/*}
listen=$(ss -Hltn "sport = :$port" 2>/dev/null | tr -s ' ' | head -n 2 | tr '\n' ';')
listen=${listen%;}
nfd=$(ls "/proc/${pid:-0}/fd" 2>/dev/null | wc -l)
logger -t lantern-health "$UNIT (pid ${pid:-?}) isn't answering on $URL (listening: ${listen:-nothing on :$port}; open files: $nfd): saving its stacks to the log and restarting it"
systemctl kill --kill-whom=main -s USR1 "$UNIT" 2>/dev/null || true
sleep 3                                           # let the stack dump reach the journal
# A frozen app can't stop gracefully, so don't wait the 90 s stop timeout for it.
systemctl kill --kill-whom=main -s KILL "$UNIT" 2>/dev/null || true
systemctl restart "$UNIT"
logger -t lantern-health "$UNIT restarted"
