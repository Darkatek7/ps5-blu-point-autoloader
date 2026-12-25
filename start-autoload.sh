#!/bin/bash
# Persistent PS5 autoloader: run blu_autoload, wait, repeat forever.
# Each run: exploit -> elfldr -> autoloader.elf -> pldmgr on the PS5.
while true; do
  docker run --rm --network host --privileged \
    -v /home/heel/ps5:/home/heel/ps5 -w /home/heel/ps5 \
    python:3.13-slim python3 -u blu_autoload.py \
    --iface ens18 --target-ip 10.0.0.101 --firmware 13.00 --loop \
    >> /home/heel/ps5/autoload.log 2>&1
  sleep 10
done
