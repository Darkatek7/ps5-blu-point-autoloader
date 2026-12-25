FROM python:3.13-slim

WORKDIR /app
COPY blu_autoload.py autoload.txt autoloader.elf ./
COPY ps5-blu-point/ ./ps5-blu-point/

# Persistent daemon: run blu_autoload, wait, repeat forever.
# Each run: DHCPv6 exploit -> elfldr (9021) -> autoloader.elf -> pldmgr.
COPY docker-entrypoint.sh /docker-entrypoint.sh
RUN chmod +x /docker-entrypoint.sh

ENTRYPOINT ["/docker-entrypoint.sh"]
