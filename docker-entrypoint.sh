#!/bin/sh
# PS5 blu-point autoloader daemon.
# Needs host networking (raw sockets, link-local DHCPv6) + NET_RAW/NET_ADMIN.
while true; do
  python3 -u /app/blu_autoload.py \
    --iface ens18 --target-ip 10.0.0.101 --firmware 13.00 --loop
  sleep 10
done
