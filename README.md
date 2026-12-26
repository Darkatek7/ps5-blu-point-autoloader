# PS5 (FW 13.00, DHCPv6 blu-point pre-auth RCE → Relapse → autoloader)

Exploit a PS5 on firmware **13.00** with the DHCPv6 blu-point pre-auth RCE —
no Y2JB, no Store, no manual "Test Internet Connection". A Docker container
waits for the console's DHCPv6 Solicit, runs the full chain
(GOT leak → TCP pivot → KASLR leak → Relapse bootstrap → elfldr) and pushes
`autoloader.elf`, which loads the payload list from `/data/pldmgr/autoload.txt`.
IPv4 keeps working after the exploit finishes.

Verified: **9/10 cold boots** succeed (102–112 s boot-to-jailbreak),
including buffer variants `N+0x49998` / `N+0x49db0` / `N+0x49e30`.

## Layout

| Path | What |
|---|---|
| `ps5-blu-point/` | The exploit: `exploit.py` (driver), `rop.py`, `offsets.py`, `kaslr_leak.py`, `chains/relapse*.py`, `poc.py`, `external/` |
| `blu_autoload.py` | Host glue: runs `exploit.py`, waits for elfldr (9021), pushes `autoloader.elf` |
| `Dockerfile`, `docker-compose.yml`, `docker-entrypoint.sh` | Host-networked, privileged container (`ps5-autoload`) — raw sockets need root |
| `autoload.txt` | Payload list (pldmgr format, pushed to `/data/pldmgr/autoload.txt`) |
| `autoloader.elf`, `ps5rdbg.elf` | Payloads pushed by the container |
| `firmware/` | 13.00 memory dumps used to verify `libSceNet` / `libSceLibcInternal` / `libkernel` offsets |
| `test10.py` | 10× power-off → normal MCP boot → ftpsrv check harness |
| `probe6.py`, `gdb_catch.py`, `walk_list.py`, `analyze_sce_net.py` | Debugging helpers |

## Run with Docker Compose

Requirements: Docker + Compose v2 on a host sharing the LAN with the PS5.
The exploit needs raw sockets, so the container runs with host networking and
`privileged: true` (see `docker-compose.yml`). It loops forever: every cycle
runs `blu_autoload.py`, then sleeps 10 s and tries again.

```bash
git clone https://github.com/Darkatek7/ps5-blu-point-autoloader.git
cd ps5-blu-point-autoloader
docker compose up -d --build   # build image ps5-autoload:latest, start daemon
docker logs -f ps5-autoload    # watch Solicit / GOT / KASLR / DONE
docker compose ps              # container status
docker compose restart         # restart the daemon
docker compose down            # stop (image stays)
docker compose up -d           # start again (no rebuild)
```

Host reboot: the container restarts itself (`restart: unless-stopped`).
For a truly hands-free host, add an `@reboot` cron entry:

```cron
@reboot cd /opt/ps5-blu-point-autoloader && docker compose up -d   # where you cloned it
```

### Configure your setup

**Everything is configured via environment variables — nothing deployment
specific is hardcoded in code** (12-factor). CLI flags still exist and win
over the environment; the environment wins over defaults.

| Variable | Meaning | Default |
|---|---|---|
| `TARGET_IP` | PS5 IPv4 address (its DHCPv4 lease) | — **required** |
| `IFACE` | network interface facing the PS5 (L2) | `eth0` |
| `PS5_FIRMWARE` | PS5 firmware version | `13.00` |
| `PS5_MAC` | PS5 MAC — the IPv6 link-local is **derived** from it (EUI-64) | unset → derived from ARP at runtime |
| `PS5_LL` | PS5 IPv6 link-local, explicit (overrides `PS5_MAC`) | unset → derived |
| `PAYLOAD` | blu-point payload name | `relapse` |
| `RETRY_DELAY` | seconds between whole-cycle retries | `10` (Docker entrypoint) / `2` (in-process `--loop`) |
| `DATA_DIR` | FHS standard: payloads, `autoloader.elf` | `/var/lib/ps5-blu-point` |
| `LOG_DIR` | FHS standard: `autoload.log`, test logs | `/var/log/ps5-blu-point` |
| `ELFDR_PORT` | elfldr payload port (NOT the 9020 exploit pivot) | `9021` |
| `AUTOLOADER` / `CONFIG` | explicit paths, override `DATA_DIR` | `$DATA_DIR/autoloader.elf` → falls back to the copy bundled with the code (e.g. `/app/autoloader.elf`), `$DATA_DIR/autoload.txt` |

Deployment-specific values (tested here: `IFACE=ens18`,
`TARGET_IP=10.0.0.101`, `PS5_MAC=b4:1f:4d:2f:ff:33`) are set in
`docker-compose.yml` under `environment:` — edit them there, no rebuild
needed for env changes (the entrypoint reads them at start).

The PS5's link-local address is derived from `PS5_MAC`, or auto-detected
from its DHCPv6 Solicit / ARP entry at runtime when neither is set.
The `ps5-blu-point/` directory is bind-mounted read-only, so exploit
changes apply on the next cycle without a rebuild — only `blu_autoload.py`,
`autoload.txt` and `autoloader.elf` are baked into the image (rebuild to
change those). `DATA_DIR` / `LOG_DIR` are bind-mounted (see compose file)
so payloads and logs survive container rebuilds.

**Exit codes:** `0` success, `1` transient failure (retried), `2`
configuration error (bad `IFACE`, missing `autoloader.elf`, unknown
`PS5_FIRMWARE`, …) — the wrappers do NOT retry on `2`, they exit so you
fix the environment.

Notes:

## Firmware support

Offset tables for `libSceNet`, `libSceLibcInternal`, `libkernel` and the
kernel are already in `ps5-blu-point/offsets.py` for **2.00–13.60**
(`SCENET` additionally covers 14.00; `LC_GADGETS` / `LK_WRAPPERS` /
`KERNEL` stop at 13.60). Switch firmware with the `--firmware` flag
(`docker-entrypoint.sh` passes it to `blu_autoload.py` → `exploit.py`);
no code change needed for a listed version.

**End-to-end verified in this setup: 13.00 only** (9/10 cold boots,
`firmware/` dumps). Other versions are table-complete from blu-point
but not yet boot-tested here — open a
[firmware support issue](https://github.com/Darkatek7/ps5-blu-point-autoloader/issues/new?template=firmware-support.yml)
if one fails or works, so the table gets a verified checkmark.

## Debugging notes

- `libSceNet` offsets match 13.20 except the NetPool receive buffer:
  `buf_hdr=0x49970`, `buf_recv=0x49998`, `data_start=0x49988` — but the
  actual buffer wanders (`+0x49998`, `+0x49db0`, `+0x49e30`), so the exploit
  uses the leaked buffer address (`recv buffer = bk + 0x28`), never a fixed offset.
- No `repair_net_state()` in the bootstrap or in `stage_done()` (kills IPv4 on 13.00).
- `halt=True` at DONE keeps the DHCPv6 thread parked so the network stack survives.
- The KASLR chain needs the `usleep(100ms)` before the route read, and the
  `read()` pivot (not `recvfrom(MSG_WAITALL)`) — both verified by marker tests.
- `sendnotif("KASLR OK")` disabled: dispatcher state varies per boot.
- Low buffers (`< N+0x49d00`) are re-negotiated up to 3 times, then accepted.

## Debugging notes

- Error history: FTP `10.0.0.101:2121`, `/system_data/priv/error/history/` —
  `CE-108262-9` (`NPXS40082`) is only a symptom; the cause is in the kernel log.
- Kernel log: `klogsrv` on port `3232` (`nc 10.0.0.101 3232`) — only live while
  the jailbreak runs, so start the capture before the crash.
- `ps5rdbg` (GDB) on port `9256`.
