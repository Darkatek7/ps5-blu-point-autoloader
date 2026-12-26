#!/bin/bash
# Persistent PS5 autoloader (no Docker): run blu_autoload, wait, repeat.
# Each run: exploit -> elfldr (9021) -> autoloader.elf -> pldmgr on the PS5.
#
# ALL settings come from environment variables (12-factor), none are
# hardcoded here. Put them in /etc/ps5-blu-point.env or export them:
#   IFACE, TARGET_IP, PS5_FIRMWARE, PS5_MAC (or PS5_LL), PAYLOAD,
#   RETRY_DELAY, DATA_DIR, LOG_DIR, AUTOLOADER, CONFIG
# Defaults: IFACE=eth0, PS5_FIRMWARE=13.00, PAYLOAD=relapse,
#           DATA_DIR=/var/lib/ps5-blu-point, LOG_DIR=/var/log/ps5-blu-point
# TARGET_IP is required.

set -u

# Optional env file (standard systemd/12-factor location).
if [ -f /etc/ps5-blu-point.env ]; then
  set -a; . /etc/ps5-blu-point.env; set +a
fi

: "${RETRY_DELAY:=10}"
: "${DATA_DIR:=/var/lib/ps5-blu-point}"
: "${LOG_DIR:=/var/log/ps5-blu-point}"

if [ -z "${TARGET_IP:-}" ]; then
  echo "[-] TARGET_IP is not set (export TARGET_IP or put it in /etc/ps5-blu-point.env)"
  exit 2
fi

mkdir -p "$DATA_DIR" "$LOG_DIR"
LOG="$LOG_DIR/autoload.log"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

while true; do
  python3 -u "$SCRIPT_DIR/blu_autoload.py" --loop >> "$LOG" 2>&1
  rc=$?
  if [ "$rc" -eq 2 ]; then
    echo "[-] blu_autoload.py exited with code 2 (configuration error). Not retrying."
    echo "    Last log lines:"
    tail -n 20 "$LOG"
    exit 2
  fi
  echo "[-] cycle failed (exit $rc); retrying in ${RETRY_DELAY}s ..."
  sleep "$RETRY_DELAY"
done
