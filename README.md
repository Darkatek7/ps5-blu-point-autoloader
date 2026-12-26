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
- **Real hardware end-to-end:** 13.00 is the verified configuration in this Docker setup. Other versions have complete offset tables and pass offline checks, but are **not yet hardware-verified with this autoloader wrapper** — please report results with the [firmware support template](https://github.com/Darkatek7/ps5-blu-point-autoloader/issues/new?template=firmware-support.yml).

Firmware dumps (Sony SPRX binaries) are **not included** in this repository; supply your own locally for the NID/byte/emulation tiers if you want to verify another version.

## Requirements

- Docker + Compose v2 on Linux with host networking (raw sockets are required; the container runs `privileged: true`)
- PS5 and Docker host on the **same Layer-2 network segment** (same switch/VLAN or direct Ethernet)
- DHCPv6 **disabled on your router/UniFi** so the container's rogue DHCPv6 server is the only responder
- PS5 firmware in the supported range (`2.00–13.60`, tested with `13.00`)
- For the default mode: a pldmgr setup on the PS5 (`/data/pldmgr/autoload.txt`), or use `--use-config` to push ELF files from the host instead

## Quick start (Docker Compose)

```bash
git clone https://github.com/Darkatek7/ps5-blu-point-autoloader.git
cd ps5-blu-point-autoloader

cp .env.example .env
# edit .env: IFACE, TARGET_IP, FIRMWARE (optionally PS5_LL)
docker compose up -d --build
docker logs -f ps5-autoload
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
| `RETRY_DELAY` | `2` | Seconds between failed whole-cycle retries |
| `PAYLOAD_DELAY` | `15` | Seconds to wait after elfldr comes up before pushing payloads (kernel memory settle on 4.51) |
| `ELFLDR_PORT` | `9021` | Payload port served by elfldr after the exploit |

Invalid configuration (bad `IFACE`/`TARGET_IP`/`FIRMWARE`, invalid `PS5_MAC`, missing autoloader/payload files) exits with code **2** and a clear message instead of retrying forever. For manual runs, the same variables are read by `blu_autoload.py`; CLI flags override environment values. The legacy aliases `PS5_FIRMWARE` and `ELFDR_PORT` are also accepted.

`ps5-blu-point/` is bind-mounted read-only; code changes take effect on the next container cycle without rebuilding. Rebuild after changing `blu_autoload.py`, `autoloader.elf`, or the entrypoint:

```bash
docker compose up -d --build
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

Manual host mode needs Python 3.8+ and root/sudo; on Windows, use Scapy + Npcap for Router Advertisements (see `ps5-blu-point/README.md`).

## Troubleshooting

**First collect a diagnostic report** instead of pasting raw terminal output:

```bash
python3 scripts/collect_logs.py --iface eth0 --target-ip 10.77.0.2 --firmware 13.00
```

This writes `ps5-autoload-report-YYYYMMDD-HHMMSS.md` containing git/version info, container inspect summary, network/port checks and recent `docker logs`. By default IPv4/IPv6 addresses, MAC addresses and secrets are replaced with placeholders; use `--raw` only for a private report. Attach the generated `.md` to the GitHub issue.

Common issues:

- **No Solicit / ASLR timeout**: PS5 and host must share an L2 segment; disable DHCPv6 on the router; make sure IPv6/link-local is enabled on `IFACE`; cold-boot the PS5 once. Waking from rest mode resumes the old session instead of making a fresh DHCPv6 request.
- **One attempt per boot**: after a failed attempt, power-cycle the PS5 completely (cold boot); retrying without a reboot often fails because lease/buffer state is already consumed.
- **Duplicate runners**: stop/disable any old systemd service or manual loop before using Docker Compose.
- **Collector shows `ftpsrv` down but `elfldr` up**: check `/data/pldmgr/autoload.txt` and give pldmgr a few seconds to start payloads.
- **Firmware fails at a stage**: open a firmware-support issue with the collected report and the exact firmware version.

## Verification and development

No external Python dependencies are needed for the offline chain checks:

```bash
# compile all Python sources
python3 -m compileall -q blu_autoload.py ps5-blu-point scripts tests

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
| `Dockerfile`, `docker-compose.yml`, `docker-entrypoint.sh` | Host-networked privileged container daemon |
| `.env.example` | Configuration template for Compose |
| `autoloader.elf` | Default autoloader payload pushed to elfldr (loads pldmgr list on PS5) |
| `autoload.txt` | Example host-side payload list for `--use-config` |
| `scripts/collect_logs.py` | Anonymized diagnostic report collector for bug reports |
| `ps5-blu-point/` | Core exploit: driver, firmware offsets, ROP chains, KASLR, Relapse stages, tools |
| `ps5-blu-point/offsets.py` | 57 firmware offset sets (56 full kernel-chain versions + 14.00 SCENET-only) |
| `ps5-blu-point/tools/` | `verify.py` (NID/byte/chain/emulator tiers), `replay_chain.py`, `verify_offsets.py` |
| `tests/` | Unit tests for firmware table coverage and log redaction |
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
