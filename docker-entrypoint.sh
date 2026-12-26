#!/bin/sh
# PS5 blu-point autoloader daemon (Docker entrypoint).
#
# Needs host networking (raw sockets, link-local DHCPv6) + NET_RAW/NET_ADMIN.
#
# ALL settings come from environment variables (12-factor). None of the
# deployment-specific values are hardcoded here. See the "Configuration"
# section of README.md for the full variable table, or run:
#   python3 /app/blu_autoload.py --help
#
# The retry loop lives here on purpose: the exploit is one-shot per PS5 boot,
# so on any failure we wait RETRY_DELAY seconds and try again (this matches
# the "one boot = one attempt" behaviour of the previous hardcoded version).
# Exit code 2 from blu_autoload.py is a CONFIGURATION error (bad IFACE,
# missing autoloader, unknown firmware, ...): retrying would only spam the
# same failure, so we exit 2 and let the container orchestrator handle it
# (docker compose restart policy / the host can fix the env and re-run).

: "${RETRY_DELAY:=10}"   # seconds between whole-cycle retries

while true; do
  python3 -u /app/blu_autoload.py --loop
  rc=$?
  if [ "$rc" -eq 2 ]; then
    echo "[-] blu_autoload.py exited with code 2 (configuration error)."
    echo "    Check IFACE / TARGET_IP / PS5_FIRMWARE / PS5_MAC / DATA_DIR / LOG_DIR."
    echo "    Not retrying; fix the environment and restart the container."
    exit 2
  fi
  echo "[-] cycle failed (exit $rc); retrying in ${RETRY_DELAY}s ..."
  sleep "$RETRY_DELAY"
done
