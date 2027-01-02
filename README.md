# PS5 blu-point autoloader

Boot-to-jailbreak autoloader for PlayStation 5 using the **DHCPv6 blu-point pre-auth RCE → Relapse → elfldr** chain. No Y2JB, no Store tile, no manual "Test Internet Connection".

A Docker container waits for the PS5's DHCPv6 Solicit, runs the full exploit chain (ASLR bypass → GOT leak → TCP pivot → KASLR leak → Relapse kernel exploit → elfldr), and pushes `autoloader.elf`, which loads the payload list from `/data/pldmgr/autoload.txt`.

> **Authorized consoles only.** This is security research / homebrew tooling for hardware you own or are explicitly allowed to test. See [SECURITY.md](SECURITY.md) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Firmware support

| Firmware | Status |
|---|---|
| **2.00 – 13.60** (56 versions) | Complete offset tables (`SCENET`, `LC_GADGETS`, `LK_WRAPPERS`, `KERNEL`) and Relapse offsets; all 56 build the complete offline chain successfully |
| **14.00** | `SCENET` userland offsets only; no `LC`/`LK`/`KERNEL` tables or Relapse chain |
| **14.42+** | Vulnerabilities patched |

**Verification status:**

- **Static/offline:** all 56 versions pass `python3 ps5-blu-point/tools/verify.py -t chain` (pivot size, KASLR size, GOT target, Relapse bootstrap and stage-chain structure; **392 checks**).
- **Emulator:** 13.00 passes the Unicorn replay (`6/6`) when the 13.00 firmware dumps are supplied locally.
- **Real hardware end-to-end:** 13.00 is the verified configuration in this Docker setup. Other versions have complete offset tables and pass offline checks, but are **not yet hardware-verified with this autoloader wrapper**.

### Hardware-verified firmware reports

| Firmware | Result |
|---|---|
| `13.00` | Verified end-to-end (jailbreak + autoloader) with this Docker setup |

If you test another firmware in `2.00–13.60`, please submit the result with the [firmware-support.yml](https://github.com/Darkatek7/ps5-blu-point-autoloader/issues/new?template=firmware-support.yml) issue template and attach a report from `scripts/collect_logs.py`.

Firmware dumps (Sony SPRX binaries) are **not included** in this repository; supply your own locally for the NID/byte/emulation tiers if you want to verify another version.

## Requirements

- Docker + Compose v2 on Linux with host networking (raw sockets are required; the container runs `privileged: true`)
- PS5 and Docker host on the **same Layer-2 network segment** (same switch/VLAN or direct Ethernet)
- DHCPv6 **disabled on your router/UniFi** so the container's rogue DHCPv6 server is the only responder (or set `WIFI_WORKAROUND=1` to win the race anyway, see [Wi-Fi / router with DHCPv6](#wifi--router-with-dhcpv6-wifi_workaround1))
- PS5 firmware in the supported range (`2.00–13.60`, tested with `13.00` and `13.60`)
- For the default mode: a pldmgr setup on the PS5 (`/data/pldmgr/autoload.txt`), or use `--use-config` to push ELF files from the host instead

> **No router or hotspot needed.** Any Linux host (Raspberry Pi, mini-PC, NAS, or bridged Linux VM) on the same LAN / Layer-2 segment works, as long as DHCPv6 is disabled on the main router.

## Quick start (Docker Compose)

Prebuilt images are published to the GitHub Container Registry for `linux/amd64` and `linux/arm64`:

```bash
git clone https://github.com/Darkatek7/ps5-blu-point-autoloader.git
cd ps5-blu-point-autoloader

cp .env.example .env
# edit .env: IFACE, TARGET_IP, FIRMWARE (optionally PS5_LL)
docker compose pull
docker compose up -d
docker logs -f ps5-autoload
```

The image is `ghcr.io/darkatek7/ps5-blu-point-autoloader:latest` (tags `latest`, `main`, version tags and commit SHAs).

To build locally instead (for example after editing code in this checkout):

```bash
docker compose up -d --build
```

Then cold-boot the PS5 normally (or trigger a network reconnect). The container sends IPv6 Router Advertisements and waits for the PS5's DHCPv6 Solicit.

A successful run shows:

```text
[+] N = ... confirmed
[+] LC = ... (libSceLibcInternal)
[+] LK = ... (libkernel)
TCP PIVOT: rop=...B, outer=...B
[+] Received 495 bytes
[+] kernel_base = 0xffffffff...
[+] Echo: 0xdeadbeef 0xcafef00d
RELAPSE: DONE — DHCPv6 thread exited, TCP closed
[+] elfldr is accepting connections
[+] autoloader.elf (...) sent
*** done: all payloads pushed ***
```

After success: elfldr listens on `9021`, ftpsrv on `2121`, and IPv4 stays alive. If pldmgr is configured, the payloads from `/data/pldmgr/autoload.txt` start automatically.

`*** done: all payloads pushed ***` only confirms that the host uploaded the payload(s) to elfldr. The PS5-side autoloader/pldmgr continues running the payload list afterwards, including any `!<ms>` delays in its `autoload.txt`; the host log can therefore say "done" before the last PS5 payload has finished starting.

### Wi-Fi / router with DHCPv6 (`WIFI_WORKAROUND=1`)

By default the exploit can only win if it is the only DHCPv6 server on the
link (DHCPv6 off on the router). When that is not possible — the PS5 is on
Wi-Fi, or the router is also a DHCPv6 server — set `WIFI_WORKAROUND=1` and
`PS5_MAC`.

How it works:

1. **RA flood** — the guard sends the exploit's Router Advertisement (M=1, O=1)
   every 100 ms instead of every 2 s, so a cold-booting console always sees it
   and starts DHCPv6.
2. **ND poison** — the guard sends unsolicited Neighbor Advertisements (type
   136, Override flag) to the router for the PS5 link-local address, with the
   host MAC as target link-layer address. The router then sends the PS5-bound
   unicast Advertise/Reply to the host MAC. The PS5 sees only the host's
   Advertise, so the exploit wins the exchange. On exit the real mapping is
   restored.

Requirements and limits:

- The PS5 and the host must still share the Layer-2 segment. The workaround
  changes who receives the router's reply, not the reachability.
- The router link-local and MAC are read from the default IPv6 route and the
  neighbour table; override with `ROUTER_LL` / `ROUTER_MAC` if needed.
- Set `PS5_MAC` (recommended). Without it the RA flood still runs, but ND
  poison is skipped because the PS5 link-local is unknown.
- Linux only (`ip` command, `AF_PACKET` raw socket, root).

Standalone (diagnostics): `sudo python3 wifi_l2.py --iface wlan0 --ps5-mac aa:bb:cc:dd:ee:ff --duration 600`.

### Configuration

`.env` (or environment variables) controls `docker-compose.yml`:

| Variable | Default | Meaning |
|---|---|---|
| `IFACE` | `eth0` | Linux interface facing the PS5 |
| `TARGET_IP` | `10.77.0.2` | PS5 IPv4 address (DHCPv4 or static) |
| `FIRMWARE` | `13.00` | PS5 firmware version, e.g. `12.70`, `13.20`, `13.60` |
| `PS5_LL` | empty | Optional PS5 IPv6 link-local address filter (useful on busy LANs) |
| `PS5_MAC` | empty | Optional PS5 MAC address; derives the link-local via EUI-64 if `PS5_LL` is empty |
| `PAYLOAD` | `relapse` | Exploit payload name |
| `WIFI_WORKAROUND` | `0` | `1` arms the fast RA flood + ND poison (Wi-Fi / router with DHCPv6) |
| `ROUTER_LL` | auto | Optional router link-local for the ND poison |
| `ROUTER_MAC` | auto | Optional router MAC for the ND poison |
| `RETRY_DELAY` | `2` | Seconds between failed whole-cycle retries |
| `KASLR_SETTLE_US` | `0` | Optional settle window (us) before the KASLR route socket (e.g. `300000` on 4.51) |
| `PAYLOAD_DELAY` | `0` | Optional seconds to wait after elfldr comes up before pushing payloads (e.g. `15` on 10.01 or 4.51 if kstuff-ng reports not loaded) |
| `ELFLDR_PORT` | `9021` | Payload port served by elfldr after the exploit |
| `WEBUI_ENABLED` | `0` | Optional Web UI. Off by default; accepts `1`, `true`, `yes` (case-insensitive) |
| `WEBUI_PORT` | `9055` | Web UI listen port (used only when `WEBUI_ENABLED` is on) |
| `WEBUI_HOST` | `0.0.0.0` | Web UI bind address (used only when `WEBUI_ENABLED` is on) |
| `WEBUI_AUTO_START` / `AUTO_START` | empty | When the Web UI is on, start `blu_autoload.py --loop` on boot. Empty lets the UI decide (see below) |

Invalid configuration (bad `IFACE`/`TARGET_IP`/`FIRMWARE`, invalid `PS5_MAC`, missing autoloader/payload files) exits with code **2** and a clear message instead of retrying forever. For manual runs, the same variables are read by `blu_autoload.py`; CLI flags override environment values. The legacy aliases `PS5_FIRMWARE` and `ELFDR_PORT` are also accepted.

### Optional Web UI

The container stays a headless daemon unless you opt in. With `WEBUI_ENABLED=0` (the default), `docker-entrypoint.sh` runs the same loop as before and opens **no** listening port.

```bash
# in .env
WEBUI_ENABLED=1
# then rebuild / recreate
docker compose up -d --build
```

Open `http://<docker-host>:9055` on the LAN. Because Compose uses `network_mode: host`, the UI binds on the host itself (`WEBUI_HOST` / `WEBUI_PORT`).

The UI is a small Python standard-library server (no Flask, no CDN, no extra packages). It can:

- detect host interfaces (physical LAN names such as `eth*` / `en*` / `end*` / `wlan*` first; `lo` is hidden) and load firmware versions from `blu_autoload`
- edit every current autoloader option, with a live EUI-64 IPv6 link-local preview from `PS5_MAC`
- Start / Stop / Restart / Save & Restart the `blu_autoload.py --loop` supervisor, plus a one-shot `--dry-run`
- stream logs over Server-Sent Events, and collect an anonymized diagnostic report in the browser

Saved settings live in `/data/webui-config.json` on the `ps5-autoload-data` volume, so they survive container restarts. Environment variables seed the first-run defaults.

`WEBUI_AUTO_START` (or `AUTO_START`) controls boot behaviour while the UI is enabled:

- `1` / `true` / `yes`: start the daemon automatically
- `0` / `false` / `no`: wait until you press Start
- empty: start automatically if autoloader env vars are already set, or if you enabled auto-start in the UI and saved it

> **No authentication.** The Web UI is meant for a trusted LAN. Do not publish port 9055 to the internet or an untrusted network. Anyone who can open the page can start the exploit daemon and read logs.

A configuration error (exit code 2) is shown in the UI status instead of spinning in a restart loop. Stop / Restart / container SIGTERM terminate the autoloader process group.

`ps5-blu-point/` is bind-mounted read-only; code changes take effect on the next container cycle without rebuilding. Rebuild after changing `blu_autoload.py`, `wifi_l2.py`, `webui.py`, `autoloader.elf`, or the entrypoint:

```bash
# local source build
docker compose up -d --build
```

To update a deployed prebuilt image:

```bash
docker compose pull
docker compose up -d
```

Host reboot: the container restarts itself (`restart: unless-stopped`).

> **Only run one instance.** Do not run a systemd unit or a second `blu_autoload.py --loop` alongside the container; two exploit instances compete for the same DHCPv6/TCP exchange and cause random failures.

## How it works

1. **Router Advertisement**: the host advertises `M=1,O=1`; the PS5 sends a DHCPv6 Solicit.
2. **ASLR bypass**: oversized Advertise with `IA_NA` leaks heap metadata; the real `libSceNet` receive buffer address is derived from the leak.
3. **GOT leak**: DNS overflow + fake-chunk unlink + timer chain leaks `libSceLibcInternal` and `libkernel` bases.
4. **TCP pivot**: timer-2 ROP opens `:9020`, accepts the host, sets `SO_RCVLOWAT=0x500`, reads the 1280-byte KASLR chain, and pivots into it.
5. **KASLR leak**: route-socket leak sends 495 bytes over TCP; `recvmsg(MSG_WAITALL)` reads the padded 4096-byte Relapse bootstrap.
6. **Relapse**: kernel read/write + privilege escalation + kexp + elfldr launch; `stage_done` repairs stale timer/session lists, releases `sceNetSync(3)`, and exits the hijacked thread so IPv4 and the shell stay healthy.
7. **Autoload**: `blu_autoload.py` waits for elfldr on `9021` and pushes `autoloader.elf`, which loads `/data/pldmgr/autoload.txt` on the PS5.

## Manual usage (without Docker)

```bash
# same L2 segment; root is required for raw sockets
sudo python3 blu_autoload.py --iface eth0 --target-ip 10.77.0.2 --firmware 13.00

# list supported firmware versions
python3 blu_autoload.py --list-firmware

# elfldr already running: only push the autoloader
sudo python3 blu_autoload.py --skip-exploit --target-ip 10.77.0.2

# alternative mode: push ELF files listed in autoload.txt instead of autoloader.elf
sudo python3 blu_autoload.py --iface eth0 --target-ip 10.77.0.2 \
  --use-config --config autoload.txt --payload-dir /path/to/elfs

# show the plan without touching the console
python3 blu_autoload.py --dry-run
```

`autoload.txt` format: one ELF filename per line (relative to `--payload-dir`), `#` comments, `!<ms>` delay before the next payload.

Manual host mode needs Python 3.8+ and root/sudo; on Windows use Scapy + Npcap for Router Advertisements, and on macOS use Scapy (`pip install scapy`) — see `ps5-blu-point/README.md`.

## Troubleshooting

**First collect a diagnostic report** instead of pasting raw terminal output:

```bash
python3 scripts/collect_logs.py --iface eth0 --target-ip 10.77.0.2 --firmware 13.00
```

This writes `ps5-autoload-report-YYYYMMDD-HHMMSS.md` containing git/version info, container inspect summary, network/port checks and recent `docker logs`. By default IPv4/IPv6 addresses, MAC addresses and secrets are replaced with placeholders; use `--raw` only for a private report. Attach the generated `.md` to the GitHub issue.

Common issues:

- **No Solicit / ASLR timeout**: PS5 and host must share an L2 segment; disable DHCPv6 on the router (or set `WIFI_WORKAROUND=1` with `PS5_MAC` when you cannot); make sure IPv6/link-local is enabled on `IFACE`; cold-boot the PS5 once. Waking from rest mode resumes the old session instead of making a fresh DHCPv6 request.
- **One attempt per boot**: after a failed attempt, power-cycle the PS5 completely (cold boot); retrying without a reboot often fails because lease/buffer state is already consumed.
- **Duplicate runners**: stop/disable any old systemd service or manual loop before using Docker Compose.
- **Collector shows `ftpsrv` down but `elfldr` up**: check `/data/pldmgr/autoload.txt` and give pldmgr a few seconds to start payloads.
- **`kstuff not found` / downstream payloads fail on 10.01 or 4.51**: set `PAYLOAD_DELAY=15` in `.env` and rebuild/recreate the container, so kstuff-ng has time to initialize before the payload list starts.
- **Host says `done` before payloads finish**: expected; the host only finishes the upload to elfldr. The PS5-side autoloader keeps running the list (and its `!<ms>` delays) asynchronously.
- **Firmware fails at a stage**: open a firmware-support issue with the collected report and the exact firmware version.

## FAQ

**I don't have `pldmgr` on the PS5 yet. Can I still run this?**
Yes. After the exploit finishes, `elfldr` listens on port `9021`, so you can push payloads manually once. Alternatively, use `--use-config` to push host-side ELF files listed in `autoload.txt` (see [Manual usage](#manual-usage-without-docker)).

**Can I run this with Docker Desktop on Windows or macOS?**
Not reliably. `network_mode: host` does not pass raw sockets cleanly on Docker Desktop. Use a real Linux host, Raspberry Pi, or bridged Linux VM. For manual runs without Docker, Windows uses Scapy + Npcap and macOS uses Scapy (`pip install scapy`) for Router Advertisements — see [`ps5-blu-point/README.md`](ps5-blu-point/README.md).

**Does this work on an ESP32 or LuckFox Pico?**
LuckFox Pico and other small Linux SBCs work well as a dedicated LAN box. ESP32 is not supported by this Python/Docker stack.

## Verification and development

No external Python dependencies are needed for the offline chain checks:

```bash
# compile all Python sources
python3 -m compileall -q blu_autoload.py webui.py ps5-blu-point scripts tests

# unit tests (firmware table counts, collector redaction)
python3 -m unittest discover -s tests -v

# build and validate chains for all 56 firmware versions
python3 ps5-blu-point/tools/verify.py -t chain

# optional: NID / byte / Unicorn checks for one firmware (needs local dumps)
# place dumps at ps5-blu-point/firmware/<fw>/libSceNet.sprx,
# libSceLibcInternal.sprx and libkernel_sys.sprx first (not included)
python3 ps5-blu-point/tools/verify.py -f 13.00 -t nid,bytes,emu
```

The GitHub Actions workflow runs compile checks, the unit tests and the 56-version chain check on every push/PR.

## Repository layout

| Path | Purpose |
|---|---|
| `blu_autoload.py` | Host glue: exploit runner, elfldr wait, autoloader/ELF push, `--loop`, firmware listing |
| `webui.py`, `webui/` | Optional stdlib Web UI and process supervisor (`WEBUI_ENABLED`) |
| `Dockerfile`, `docker-compose.yml`, `docker-entrypoint.sh` | Host-networked privileged container daemon |
| `.env.example` | Configuration template for Compose |
| `autoloader.elf` | Default autoloader payload pushed to elfldr (loads pldmgr list on PS5) |
| `autoload.txt` | Example host-side payload list for `--use-config` |
| `scripts/collect_logs.py` | Anonymized diagnostic report collector for bug reports |
| `ps5-blu-point/` | Core exploit: driver, firmware offsets, ROP chains, KASLR, Relapse stages, tools |
| `ps5-blu-point/offsets.py` | 57 firmware offset sets (56 full kernel-chain versions + 14.00 SCENET-only) |
| `ps5-blu-point/tools/` | `verify.py` (NID/byte/chain/emulator tiers), `replay_chain.py`, `verify_offsets.py` |
| `tests/` | Unit tests for firmware tables, log redaction, and the optional Web UI |
| `.github/` | CI workflow and issue templates |

## Credits and license

This autoloader wraps and builds on the work of others:

- **Original DHCPv6 blu-point exploit chain:** [Gl0ttis/ps5-blu-point](https://github.com/Gl0ttis/ps5-blu-point) by Gl0ttis and contributors (ASLR/GOT leak, KASLR leak, ROP chain).
- **Relapse AIO UAF / kernel R/W / wobkot:** [ufm42/wobkot](https://github.com/ufm42/wobkot) by ufm42; additional Relapse fixes by [Singh2996](https://github.com/Singh2996); testing and domain knowledge by [Dr.Yenyen](https://github.com/DrYenyen).
- **kexp kernel payload:** [ufm42/kexp](https://github.com/ufm42/kexp) by ufm42 (MIT).
- **ELF loader / payload delivery:** [ps5-payload-dev/elfldr](https://github.com/ps5-payload-dev/elfldr) (GPL-3.0).
- **Autoloader projects:** [itsPLK/ps5-unified-autoloader](https://github.com/itsPLK/ps5-unified-autoloader) (source of `autoloader.elf`, GPL-3.0) and [itsPLK/ps5-y2jb-autoloader](https://github.com/itsPLK/ps5-y2jb-autoloader) (autoload/`autoload.txt` workflow and format inspiration, GPL-3.0).
- **Configuration hardening ideas:** [NotUncleBob](https://github.com/NotUncleBob) (MergeConflict) via [PR #2](https://github.com/Darkatek7/ps5-blu-point-autoloader/pull/2): env-driven defaults, `PS5_MAC` link-local derivation, config-error exit code.

See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for provenance, third-party components and their licenses. No warranty is provided and use is at your own risk. This repository does not redistribute Sony firmware binaries.
