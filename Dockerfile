FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1

WORKDIR /app
COPY blu_autoload.py autoload.txt autoloader.elf webui.py ./
COPY webui/ ./webui/
COPY scripts/collect_logs.py ./scripts/collect_logs.py
COPY ps5-blu-point/ ./ps5-blu-point/

# Persistent daemon: run blu_autoload, wait, repeat forever.
# Each run: DHCPv6 exploit -> elfldr (9021) -> autoloader.elf -> pldmgr.
# Optional Web UI is started only when WEBUI_ENABLED is 1/true/yes.
COPY docker-entrypoint.sh /docker-entrypoint.sh
RUN chmod +x /docker-entrypoint.sh && mkdir -p /data && \
    apt-get update && apt-get install -y --no-install-recommends iputils-ping && \
    rm -rf /var/lib/apt/lists/*

ENTRYPOINT ["/docker-entrypoint.sh"]
