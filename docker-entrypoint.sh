#!/bin/sh
# PS5 blu-point autoloader daemon.
# Needs host networking (raw sockets, link-local DHCPv6) + NET_RAW/NET_ADMIN.
#
# Configuration comes from environment variables / .env through docker-compose:
#   IFACE       interface facing the PS5 (default: eth0)
#   TARGET_IP   PS5 IPv4 address (default: 10.77.0.2)
#   FIRMWARE    PS5 firmware version (default: 13.00)
#   PS5_LL      optional PS5 IPv6 link-local address filter
#   PS5_MAC     optional PS5 MAC; derives the link-local (EUI-64)
#   ELFLDR_PORT optional elfldr port (default: 9021)
#   PAYLOAD     exploit payload (default: relapse)
#   RETRY_DELAY seconds between failed whole-cycle retries (default: 2)
#   WEBUI_ENABLED  optional Web UI (default: 0 / off). Accepts 1, true, yes.
#   WEBUI_PORT     Web UI listen port (default: 9055)
#   WEBUI_HOST     Web UI bind address (default: 0.0.0.0)
#   WEBUI_AUTO_START / AUTO_START  start the daemon when the Web UI boots
#   DATA_DIR       persistent Web UI config directory (default: /data)
# blu_autoload.py itself reads these variables (CLI flags override).
#
# When WEBUI_ENABLED is off, this script runs the original headless loop and
# does not start an HTTP server or open a listening port.
set -u

APP_DIR="${APP_DIR:-/app}"
TARGET_IP="${TARGET_IP:-10.77.0.2}"
PS5_WEB_PORT="${PS5_WEB_PORT:-8084}"
GATE_POLL_INTERVAL="${GATE_POLL_INTERVAL:-5}"
SETTLE_DELAY="${SETTLE_DELAY:-30}"

webui_flag=$(printf '%s' "${WEBUI_ENABLED:-0}" | tr '[:upper:]' '[:lower:]')
case "$webui_flag" in
  1|true|yes)
    DATA_DIR="${DATA_DIR:-/data}"
    export DATA_DIR
    mkdir -p "$DATA_DIR"
    exec python3 -u "$APP_DIR/webui.py"
    ;;
esac

while true; do
  # Wait until: PS5 reachable AND its web UI (post-exploit) is NOT already up.
  python3 -u "$APP_DIR/wait_gate.py" \
    --target-ip "$TARGET_IP" \
    --http-port "$PS5_WEB_PORT" \
    --poll-interval "$GATE_POLL_INTERVAL"

  python3 -u "$APP_DIR/blu_autoload.py"
  rc=$?

  if [ "$rc" -eq 2 ]; then
    echo "[-] Configuration error (exit 2). Fix IFACE / TARGET_IP / FIRMWARE /"
    echo "    PS5_MAC / ELFLDR_PORT / payload files in .env, then run:"
    echo "    docker compose up -d"
    exit 2
  fi

  if [ "$rc" -eq 0 ]; then
    echo "[*] Exploit cycle succeeded — letting the PS5 boot its services ($SETTLE_DELAY s) before re-checking..."
    sleep "$SETTLE_DELAY"
  else
    sleep "${RETRY_DELAY:-2}"
  fi
done
