#!/usr/bin/env python3
"""
blu_autoload.py — glue script: PS5 blu-point (DHCPv6) exploit + automatic payload load.

What it does (default, "autoloader" mode)
-----------------------------------------
1. Runs the Gl0ttis/ps5-blu-point chain (``exploit.py --payload relapse``):
   DHCPv6 pre-auth RCE -> ASLR/KASLR bypass -> Relapse kernel exploit ->
   launches ``elfldr`` which then listens on **TCP 9021**.
2. Waits until elfldr accepts connections.
3. Pushes ONE file: ``autoloader.elf`` (itsPLK/ps5-unified-autoloader v0.1.8).
   The autoloader then runs *on the PS5*, exactly like the Y2JB chain:
   - it looks for ``/data/ps5_autoloader/autoload.txt`` (or a USB copy);
   - if there is none, it starts the bundled **Payload Manager** (pldmgr);
   - pldmgr then loads its own sequence from ``/data/pldmgr/autoload.txt``
     (kstuff, ShadowMountPlus, ftpsrv, klogsrv, ...).

   So the host only needs to do the DHCPv6 exploit + one push. All payload
   management stays on the console, as with Y2JB. No YouTube, no manual pldmgr.

With ``--use-config`` instead, step 3 pushes every ELF from a host-side
``autoload.txt`` directly (the old behaviour, for consoles without pldmgr).

Why port 9021 (not 9020)
------------------------
During the exploit, blu-point's ROP chain opens a *temporary* TCP pivot on 9020
to deliver the KASLR leak + Relapse bootstrap. After Relapse runs, ``elfldr``
serves payloads on **9021** (htons(9021) is hardcoded in wobkot-elfldr.elf, and
the official ps5-payload-dev/elfldr README sends payloads to 9021). No conflict.

Payload protocol (per ps5-payload-dev/elfldr)
---------------------------------------------
Connect to PS5:9021, send the raw ELF bytes, half-close (SHUT_WR) so elfldr sees
EOF and loads it. One connection per payload — exactly like ``nc -q0 host 9021 < p.elf``.

Config format (autoload.txt — compatible with itsPLK/ps5-y2jb-autoloader)
-------------------------------------------------------------------------
    # comment lines start with #
    kstuff.elf                 # payload file (path relative to --payload-dir)
    !2000                      # wait 2000 ms before sending the NEXT payload
    shadowmount.elf
    goldhen.elf

Usage
-----
    Everything is configurable via environment variables (12-factor).
    CLI flags win over environment variables, which win over defaults.

    IFACE=ens18 TARGET_IP=10.0.0.101 PS5_FIRMWARE=13.00 \
    PS5_MAC=b4:1f:4d:2f:ff:33 PAYLOAD=relapse \
    sudo python3 blu_autoload.py

    # elfldr already running (e.g. you ran exploit.py yourself) - only push autoloader:
    sudo python3 blu_autoload.py --skip-exploit

    # see what would happen without touching the console:
    python3 blu_autoload.py --dry-run

Configuration variables (full table in README.md):
    IFACE, TARGET_IP, PS5_FIRMWARE, PS5_MAC, PS5_LL, PAYLOAD,
    RETRY_DELAY, ELFDR_PORT, DATA_DIR, LOG_DIR, AUTOLOADER, CONFIG

autoloader.elf resolution: AUTOLOADER > $DATA_DIR/autoloader.elf > the copy
bundled with the code (baked into the image next to blu_autoload.py).

Exit codes: 0 = success, 1 = transient failure, 2 = configuration error
(bad IFACE, missing file, unknown firmware, ...). The wrappers
(docker-entrypoint.sh, start-autoload.sh, the systemd unit) must NOT
retry on exit code 2.

The PS5 needs NO manual IP: DHCPv6 is link-local, the TCP pivot / elfldr
push just use the PS5's normal DHCPv4 address (TARGET_IP). The only
PS5-side prerequisite is a working pldmgr setup (/data/pldmgr/autoload.txt).
On the UniFi, turn DHCPv6 off so the rogue server is the only one answering
the Solicit.
"""

import argparse
import os
import socket
import subprocess
import sys
import time

# ---------------------------------------------------------------------------
# Configuration (12-factor): everything is driven by environment variables,
# with CLI flags overriding them (see main()). Defaults below are sane but
# deployment-specific values (IFACE, TARGET_IP, PS5_MAC, ...) are meant to be
# supplied via the environment / a .env file, NOT hardcoded in code.
#
#   IFACE         network interface facing the PS5 (L2).            default: eth0
#   TARGET_IP     PS5 IPv4 address (its DHCPv4 address).            default: (required)
#   PS5_FIRMWARE  PS5 firmware version (8.00-13.60 full chain).     default: 13.00
#   PS5_MAC       PS5 MAC -> link-local derived (EUI-64).           default: (derive at runtime)
#   PS5_LL        PS5 IPv6 link-local (overrides MAC derivation).   default: (derive at runtime)
#   PAYLOAD       blu-point payload name.                           default: relapse
#   RETRY_DELAY   seconds between whole-cycle retries (--loop).     default: 2
#   ELFDR_PORT    elfldr payload port (NOT the 9020 exploit pivot). default: 9021
#   DATA_DIR      where payload ELFs / autoloader.elf are looked up. default: /var/lib/ps5-blu-point
#   LOG_DIR       where the daemon writes autoload.log.             default: /var/log/ps5-blu-point
#   AUTOLOADER    explicit path to autoloader.elf. default: $DATA_DIR/autoloader.elf,
#                 falling back to the copy bundled with the code (e.g. /app/).
#   CONFIG        explicit path to autoload.txt (only --use-config).default: <DATA_DIR>/autoload.txt
# ---------------------------------------------------------------------------
DEFAULT_FIRMWARE   = "13.00"      # PS5_FIRMWARE (verified version, kept as the safe default)
DEFAULT_ELFDR_PORT = 9021         # elfldr serves payloads here. 9020 is only the exploit's temporary pivot.
DEFAULT_IFACE      = "eth0"
DEFAULT_RETRY_DELAY = 2.0
DEFAULT_DATA_DIR   = "/var/lib/ps5-blu-point"
DEFAULT_LOG_DIR    = "/var/log/ps5-blu-point"

EXIT_OK, EXIT_TRANSIENT, EXIT_CONFIG = 0, 1, 2


def env(name, default):
    """Read a configuration value from the environment, falling back to default."""
    val = os.environ.get(name)
    return val if (val is not None and val != "") else default


def mac_to_link_local(mac):
    """Derive the IPv6 link-local address from a MAC (EUI-64, U/L bit flipped).

    Returns None when the MAC is missing or malformed (caller then lets the
    exploit derive it from ARP at runtime)."""
    if not mac:
        return None
    m = mac.replace(":", "").replace("-", "").strip()
    if len(m) != 12:
        return None
    try:
        b = bytes.fromhex(m)
    except ValueError:
        return None
    b0 = b[0] ^ 0x02
    return (f"fe80::{b0:02x}{b[1]:02x}:{b[2]:02x}"
            f"ff:fe{b[3]:02x}:{b[4]:02x}{b[5]:02x}")


def ensure_dirs(*dirs):
    """Best-effort creation of the standard FHS data/log directories."""
    for d in dirs:
        if not d:
            continue
        try:
            os.makedirs(d, exist_ok=True)
        except OSError as e:
            print(f"[!] could not create directory {d}: {e} (continuing)")


def resolve_autoloader(script_dir, data_dir):
    """Locate autoloader.elf.

    Precedence:
      1. AUTOLOADER env var / --autoloader (explicit)
      2. $DATA_DIR/autoloader.elf (user-provided payload, FHS data dir)
      3. the copy bundled with the code (baked into the image next to
         blu_autoload.py - the original behaviour, e.g. /app/autoloader.elf)
    """
    explicit = env("AUTOLOADER", None)
    if explicit:
        return explicit
    for cand in (os.path.join(data_dir, "autoloader.elf"),
                 os.path.join(script_dir, "autoloader.elf")):
        if os.path.isfile(cand):
            return cand
    # Nothing found: point at DATA_DIR so the error message is actionable.
    return os.path.join(data_dir, "autoloader.elf")


# ──────────────────────────── config parsing ────────────────────────────

def parse_config(path, payload_dir):
    """Parse an autoload.txt-style file.

    Returns an ordered list of steps:
        ('delay', milliseconds)   -> sleep before the next action
        ('file',  absolute_path)  -> push this ELF to elfldr

    ``!NNNN`` sets the delay (ms) applied before the next payload, matching the
    itsPLK autoloader semantics. ``#`` starts a comment; blank lines are ignored.
    """
    if not os.path.isfile(path):
        print(f"[!] config not found: {path}")
        sys.exit(EXIT_CONFIG)

    steps = []
    pending_delay_ms = 0
    with open(path, "r", encoding="utf-8") as fh:
        for lineno, raw in enumerate(fh, 1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("!"):
                try:
                    pending_delay_ms = int(line[1:])
                except ValueError:
                    print(f"[!] line {lineno}: bad delay directive {line!r} (expected !<ms>)")
                continue
            # payload filename (case-sensitive, like itsPLK)
            fpath = line if os.path.isabs(line) else os.path.join(payload_dir, line)
            steps.append(("delay", pending_delay_ms))
            pending_delay_ms = 0
            steps.append(("file", fpath))
    return steps


# ──────────────────────────── exploit runner ────────────────────────────

def run_exploit(exploit_py, iface, target_ip, firmware, verbose,
                ps5_ll=None, payload="relapse"):
    """Run blu-point's exploit.py (Relapse chain) as a subprocess.

    exploit.py sends Router Advertisements and waits for the PS5's DHCPv6
    Solicit (up to ~3 min), runs the full chain, launches elfldr, then exits.
    Needs root (raw sockets). Output is streamed straight to the terminal.
    Returns the child exit code (see module EXIT_* constants).
    """
    if not os.path.isfile(exploit_py):
        print(f"[!] exploit.py not found at: {exploit_py} (use --exploit-path)")
        return EXIT_CONFIG
    cmd = [
        sys.executable, exploit_py,
        "--iface", iface,
        "--target-ip", target_ip,
        "--firmware", firmware,
        "--payload", payload,
    ]
    if ps5_ll:
        # Fixed PS5 link-local (MAC-derived). Without it, when the PS5
        # has no ARP entry yet, foreign devices' Solicits are accepted
        # and eat all 15 ASLR attempts.
        cmd += ["--ps5-ll", ps5_ll]
    if verbose:
        cmd.append("-v")
    print(f"[*] Exploit: {' '.join(cmd)}")
    try:
        rc = subprocess.run(cmd).returncode
    except FileNotFoundError:
        print(f"[!] exploit.py not found at: {exploit_py} (use --exploit-path)")
        return EXIT_CONFIG
    # exploit.py/poc.py use exit code 2 for configuration errors (e.g. a bad
    # IFACE). Propagate it so the caller can distinguish "do not retry" from
    # "transient, retry".
    return rc


# ──────────────────────────── elfldr interaction ────────────────────────────

def wait_for_elfldr(host, port, timeout=30.0, interval=0.5):
    """Poll until something accepts TCP connections on host:port (elfldr)."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection((host, port), timeout=2):
                return True
        except OSError:
            time.sleep(interval)
    return False


def push_payload(host, port, path, retries=3, settle=0.25):
    """Send one raw ELF to elfldr over TCP, one connection per payload."""
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError as e:
        print(f"    [-] cannot read {path}: {e}")
        return False

    name = os.path.basename(path)
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            with socket.create_connection((host, port), timeout=5) as s:
                s.sendall(data)
                s.shutdown(socket.SHUT_WR)   # signal EOF -> elfldr loads what it got
                time.sleep(settle)           # let elfldr read/flush before we close
                try:
                    s.settimeout(1.0)
                    s.recv(64)               # drain any status bytes (ignored)
                except OSError:
                    pass
            print(f"    [+] {name} ({len(data)} bytes) sent")
            return True
        except OSError as e:
            last_err = e
            print(f"    [!] {name}: attempt {attempt}/{retries} failed: {e}")
            time.sleep(1.0)
    print(f"    [-] {name}: FAILED ({last_err})")
    return False


# ──────────────────────────── orchestration ────────────────────────────

def do_cycle(args, steps):
    """One full exploit -> wait -> push cycle. Returns True on success."""
    # 1) kernel exploit (unless elfldr is already up)
    if not args.skip_exploit:
        rc = run_exploit(args.exploit_path, args.iface, args.target_ip,
                         args.firmware, args.verbose, args.ps5_ll,
                         payload=args.payload)
        if rc == EXIT_CONFIG:
            print(f"[-] exploit.py exited with code {rc}: configuration error "
                  f"(not retrying)")
            args._config_error = True
            return False
        if rc != 0:
            print(f"[-] exploit.py exited with code {rc}")
            return False
    else:
        print("[*] --skip-exploit: assuming elfldr is already running")

    # 2) wait for elfldr to accept connections on 9021
    print(f"[*] Waiting for elfldr on {args.target_ip}:{args.elfldr_port} "
          f"(up to {args.wait_timeout:.0f}s) ...")
    if not wait_for_elfldr(args.target_ip, args.elfldr_port, timeout=args.wait_timeout):
        print("[-] elfldr did not come up. Is the exploit finished and the PS5 reachable?")
        return False
    print("[+] elfldr is accepting connections")

    # 3a) autoloader mode (default): push ONE file; the PS5 does the rest
    if not args.use_config:
        if not os.path.isfile(args.autoloader):
            print(f"[-] autoloader not found: {args.autoloader}")
            return False
        print(f"[*] Pushing autoloader -> {args.target_ip}:{args.elfldr_port}")
        print("    (on the PS5: no /data/ps5_autoloader/autoload.txt -> pldmgr -> "
              "/data/pldmgr/autoload.txt)")
        return push_payload(args.target_ip, args.elfldr_port, args.autoloader)

    # 3b) host-side config mode: push payloads in configured order
    ok = True
    for kind, val in steps:
        if kind == "delay":
            if val:
                print(f"    ... waiting {val} ms")
                time.sleep(val / 1000.0)
            continue
        path = val
        if not os.path.isfile(path):
            print(f"    [-] missing payload file: {path}")
            ok = False
            continue
        print(f"[*] Pushing {os.path.basename(path)} -> {args.target_ip}:{args.elfldr_port}")
        if not push_payload(args.target_ip, args.elfldr_port, path):
            ok = False
        if args.inter_payload_delay:
            time.sleep(args.inter_payload_delay)
    return ok


def print_plan(steps, args):
    print(f"Target: {args.target_ip}:{args.elfldr_port}  firmware: {args.firmware}")
    print(f"Interface: {args.iface}")
    print(f"Exploit: {'skip' if args.skip_exploit else args.exploit_path}")
    if not args.use_config:
        print(f"Mode: autoloader -> push {args.autoloader} "
              f"[{'ok' if os.path.isfile(args.autoloader) else 'MISSING'}]")
        print("Then on the PS5: autoloader -> pldmgr -> /data/pldmgr/autoload.txt")
        return
    print(f"Config: {args.config}")
    print(f"Payload dir: {args.payload_dir}")
    print("Plan:")
    for kind, val in steps:
        if kind == "delay":
            if val:
                print(f"  wait {val} ms")
        else:
            exists = os.path.isfile(val)
            mark = "ok" if exists else "MISSING"
            print(f"  push {val}  [{mark}]")


# ──────────────────────────── CLI ────────────────────────────

def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(
        description="Run PS5 blu-point Relapse exploit, then push autoloader.elf to elfldr (TCP 9021) so pldmgr starts on the PS5.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    # Defaults are read from the environment (12-factor); CLI flags override.
    ap.add_argument("--iface", default=env("IFACE", DEFAULT_IFACE),
                    help="network interface facing the PS5 (L2) [env: IFACE]")
    ap.add_argument("--target-ip", default=env("TARGET_IP", None),
                    help="PS5 IP reachable over IPv4 (its DHCPv4 address; "
                         "DHCPv6 is link-local) [env: TARGET_IP]")
    ap.add_argument("--firmware", default=env("PS5_FIRMWARE", DEFAULT_FIRMWARE),
                    help="PS5 firmware version [env: PS5_FIRMWARE]")
    ap.add_argument("--ps5-mac", default=env("PS5_MAC", None),
                    help="PS5 MAC address; its IPv6 link-local is derived "
                         "(EUI-64). Without it the exploit derives the "
                         "link-local from ARP at runtime [env: PS5_MAC]")
    ap.add_argument("--ps5-ll", default=env("PS5_LL", None),
                    help="PS5 IPv6 link-local (overrides --ps5-mac; filters "
                         "foreign DHCPv6 Solicits) [env: PS5_LL]")
    ap.add_argument("--payload", default=env("PAYLOAD", "relapse"),
                    help="blu-point payload name [env: PAYLOAD]")
    ap.add_argument("--retry-delay", type=float,
                    default=float(env("RETRY_DELAY", DEFAULT_RETRY_DELAY)),
                    help="seconds between whole-cycle retries with --loop "
                         "[env: RETRY_DELAY]")
    data_dir = env("DATA_DIR", DEFAULT_DATA_DIR)
    log_dir = env("LOG_DIR", DEFAULT_LOG_DIR)
    ap.add_argument("--autoloader", default=resolve_autoloader(script_dir, data_dir),
                    help="itsPLK unified-autoloader .elf pushed after the exploit "
                         "(default mode). Resolution: AUTOLOADER env/flag, "
                         "else $DATA_DIR/autoloader.elf, else the copy bundled "
                         "with the code")
    ap.add_argument("--use-config", action="store_true",
                    help="push payloads from a host-side --config list instead of autoloader.elf")
    ap.add_argument("--config", default=env("CONFIG", os.path.join(data_dir, "autoload.txt")),
                    help="autoload.txt-style payload list (only with --use-config) "
                         "[env: CONFIG, default $DATA_DIR/autoload.txt]")
    ap.add_argument("--payload-dir", default=None,
                    help="directory containing the ELF files (default: directory of --config)")
    ap.add_argument("--exploit-path", default=os.path.join(script_dir, "ps5-blu-point", "exploit.py"),
                    help="path to ps5-blu-point/exploit.py")
    ap.add_argument("--elfldr-port", type=int, default=env("ELFDR_PORT", DEFAULT_ELFDR_PORT),
                    help="elfldr payload port (9021; NOT the 9020 exploit pivot)")
    ap.add_argument("--skip-exploit", action="store_true",
                    help="don't run exploit.py; only push payloads to an already-running elfldr")
    ap.add_argument("--wait-timeout", type=float, default=30.0,
                    help="max seconds to wait for elfldr to accept connections")
    ap.add_argument("--inter-payload-delay", type=float, default=0.5,
                    help="extra settle time (s) after each payload push")
    ap.add_argument("--retries", type=int, default=0,
                    help="retry the whole cycle N times on failure (useful when PS5 boots late)")
    ap.add_argument("--loop", action="store_true",
                    help="repeat the whole cycle until it succeeds (on-boot daemon mode)")
    ap.add_argument("--dry-run", action="store_true", help="print the plan, touch nothing")
    ap.add_argument("-v", "--verbose", action="store_true", help="verbose exploit output")
    args = ap.parse_args()

    # --- validate / derive configuration (exit 2 = config error, do not retry) ---
    if not args.target_ip:
        ap.error("TARGET_IP is required (set the TARGET_IP environment variable "
                 "or pass --target-ip)")
    if args.ps5_ll:
        ll_source = "--ps5-ll / PS5_LL"
    elif args.ps5_mac:
        args.ps5_ll = mac_to_link_local(args.ps5_mac)
        if not args.ps5_ll:
            print(f"[!] invalid PS5_MAC: {args.ps5_mac!r} (expected "
                  f"aa:bb:cc:dd:ee:ff)")
            sys.exit(EXIT_CONFIG)
        ll_source = f"derived from PS5_MAC {args.ps5_mac}"
    else:
        ll_source = None
    if ll_source:
        print(f"[*] PS5 link-local: {args.ps5_ll} ({ll_source})")

    # --- standard FHS directories (created best-effort, writable by the daemon) ---
    ensure_dirs(data_dir, log_dir)

    if args.payload_dir is None:
        args.payload_dir = os.path.dirname(os.path.abspath(args.config)) or data_dir

    steps = []
    if args.use_config:
        steps = parse_config(args.config, args.payload_dir)
        if not any(k == "file" for k, _ in steps):
            sys.exit(EXIT_CONFIG)
    elif not os.path.isfile(args.autoloader):
        print(f"[!] autoloader not found: {args.autoloader}")
        print(f"    Looked in: {os.path.join(data_dir, 'autoloader.elf')} (DATA_DIR) "
              f"and {os.path.join(script_dir, 'autoloader.elf')} (bundled).")
        print(f"    Put autoloader.elf in {data_dir}, set AUTOLOADER, "
              f"or use --use-config.")
        sys.exit(EXIT_CONFIG)

    if args.dry_run:
        print_plan(steps, args)
        return EXIT_OK

    attempt = 0
    while True:
        attempt += 1
        args._config_error = False
        print(f"\n=== cycle {attempt} ===")
        if do_cycle(args, steps):
            print("\n*** done: all payloads pushed ***")
            return EXIT_OK
        if getattr(args, "_config_error", False):
            print("\n[-] configuration error: fix the settings and restart")
            return EXIT_CONFIG
        if not (args.loop or attempt <= args.retries):
            print("\n[-] cycle failed")
            return EXIT_TRANSIENT
        print(f"[*] retrying in {args.retry_delay:.0f}s ...")
        time.sleep(args.retry_delay)


if __name__ == "__main__":
    sys.exit(main())