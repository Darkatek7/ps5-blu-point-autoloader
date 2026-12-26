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
docker compose up -d --build   # build image ps5-autoload:13.00, start daemon
docker logs -f ps5-autoload    # watch Solicit / GOT / KASLR / DONE
docker compose ps              # container status
docker compose restart         # restart the daemon
docker compose down            # stop (image stays)
docker compose up -d           # start again (no rebuild)
```

Host reboot: the container restarts itself (`restart: unless-stopped`).
For a truly hands-free host, add an `@reboot` cron entry:

```cron
@reboot cd /home/heel/ps5-blu-point-autoloader && docker compose up -d
```

### Configure your setup

Defaults (tested): interface `ens18`, PS5 IPv4 `10.0.0.101`, firmware `13.00`.
They are baked into `docker-entrypoint.sh` — edit the `--iface`, `--target-ip`
and `--firmware` flags there, then rebuild:

```bash
docker compose up -d --build
```

The PS5's link-local address is auto-detected from its DHCPv6 Solicit
(`--ps5-ll` is only a fallback; the default `fe80::b61f:4dff:fe2f:ff33`
matches the tested console). The `ps5-blu-point/` directory is bind-mounted
read-only, so exploit changes apply on the next cycle without a rebuild —
only `blu_autoload.py`, `autoload.txt` and `autoloader.elf` are baked into
the image (rebuild to change those).

Notes:

- Turn DHCPv6 **off** on your router/UniFi so the rogue DHCPv6 server in the
  container is the only one answering the PS5's Solicit.
- Each boot = one exploit attempt. Retries without a reboot often fail
  because the lease and buffer state are already consumed.
- After success: elfldr on `9021`, ftpsrv on `2121`, ping `10.0.0.101` —
  IPv4 stays alive. Boot the console normally (BT wake via Remote Play /
  PS5 MCP `ps5_power_off` → `ps5_boot_normal`); no Y2JB, no Store step.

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
