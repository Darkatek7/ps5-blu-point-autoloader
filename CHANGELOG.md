# Changelog

All notable changes to the PS5 blu-point autoloader are documented here.

## [Unreleased]

### Fixed
- Manual macOS runs route Router Advertisement sending through Scapy/BPF, fixing Errno 42 from the Linux-only raw-socket/ICMPv6 path (PR #6).

### Changed
- GitHub Actions upgraded to Node 24-compatible major versions (`actions/checkout@v7`, `actions/setup-python@v7`, Docker actions v4/v6/v7).

## [0.2.0] - 2027-01-02

### Added
- Optional Web UI (`WEBUI_ENABLED=1`, port `9055`) with config editor, process supervisor, live SSE logs, diagnostics and a dry-run action.
- Wi-Fi / router DHCPv6 workaround (`WIFI_WORKAROUND=1`): `wifi_l2.py` floods RAs and ND-poisons the router so the host wins the DHCPv6 race; the exploit now waits for the post-lease re-Solicit.
- Prebuilt multi-arch container image on GHCR (`ghcr.io/darkatek7/ps5-blu-point-autoloader`) for `linux/amd64` and `linux/arm64`.
- [CONFIRMED_FIRMWARES.md](CONFIRMED_FIRMWARES.md) with hardware-verified reports for 8.00, 9.00, 10.01, 12.40 and 13.60 alongside earlier reports.
- CI smoke test that imports `blu_autoload`, `webui` and `wifi_l2` inside the built image, plus `wifi_l2.py` compile check.

### Fixed
- 5.50 Relapse OID C addresses corrected to `0x02A5F0AC` / `0x02A5F0B0`; fixes the kernel read timeout after the allproc lookup reported in issue #20.
- 4.xx–6.xx Relapse compatibility: RSI/RDX ordering, CONN_FD relocation, `aio_submit_read` wrappers, 4.51 support and 6.50 `node_mutex` offset.
- Docker image now includes `wifi_l2.py` (previously crashed on import at startup).

### Changed
- Host log clarifies that `done: all payloads pushed` only confirms the upload to elfldr; the PS5-side autoloader continues asynchronously.
- Documentation notes `PAYLOAD_DELAY=15` for 10.01 / 4.51 when kstuff-ng reports not loaded.
- Quick start uses `docker compose pull` for the prebuilt image, with local `--build` kept as an alternative.

### Known issues
- 5.50 hardware retest with the OID C fix is still pending (issues #20 and #22).

## [0.1.0-experimental] - 2026-12-26

- Initial public release: DHCPv6 blu-point exploit → Relapse → elfldr → autoloader.elf / pldmgr, Docker Compose daemon, diagnostic log collector, offline verification tools.
