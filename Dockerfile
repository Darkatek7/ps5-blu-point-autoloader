FROM python:3.13-slim

WORKDIR /app
COPY blu_autoload.py autoload.txt autoloader.elf ./
COPY ps5-blu-point/ ./ps5-blu-point/

# FHS-standard, configurable via DATA_DIR / LOG_DIR (see docker-compose.yml).
RUN mkdir -p /var/lib/ps5-blu-point /var/log/ps5-blu-point
# Default autoloader payload lives in DATA_DIR (bind-mounted in compose).
VOLUME ["/var/lib/ps5-blu-point", "/var/log/ps5-blu-point"]

# Persistent daemon: run blu_autoload, wait, repeat forever.
# Each run: DHCPv6 exploit -> elfldr (9021) -> autoloader.elf -> pldmgr.
# All deployment-specific values come from the environment (12-factor);
# nothing is hardcoded in the entrypoint.
COPY docker-entrypoint.sh /docker-entrypoint.sh
RUN chmod +x /docker-entrypoint.sh

ENTRYPOINT ["/docker-entrypoint.sh"]
