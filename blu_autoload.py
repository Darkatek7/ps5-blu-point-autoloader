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
    # this setup: host 10.0.0.247 (ens18), PS5 10.0.0.101 via DHCP LAN, FW 13.00:
    sudo python3 blu_autoload.py --iface ens18 --target-ip 10.0.0.101 --firmware 13.00

    # elfldr already running (e.g. you ran exploit.py yourself) — only push autoloader:
    sudo python3 blu_autoload.py --skip-exploit --target-ip 10.0.0.101

    # see what would happen without touching the console:
    python3 blu_autoload.py --dry-run

The PS5 needs NO manual IP: DHCPv6 is link-local, the TCP pivot / elfldr
push just use the PS5's normal DHCPv4 address (10.0.0.101). The only PS5-side
prerequisite is a working pldmgr setup (/data/pldmgr/autoload.txt) — which
this console already has. On the UniFi, turn DHCPv6 off so the rogue server
is the only one answering the Solicit.
"""

import argparse
import os
import socket
import subprocess
import sys
import time

# elfldr serves payloads here. 9020 is only the exploit's temporary pivot.
DEFAULT_ELFLODR_PORT = 9021
# Your console firmware. 13.00 is fully supported by blu-point (8.00-13.60 full chain).
DEFAULT_FIRMWARE = "13.00"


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
        sys.exit(f"[!] config not found: {path}")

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

def run_exploit(exploit_py, iface, target_ip, firmware, verbose, ps5_ll=None):
    """Run blu-point's exploit.py (Relapse chain) as a subprocess.

    exploit.py sends Router Advertisements and waits for the PS5's DHCPv6
    Solicit (up to ~3 min), runs the full chain, launches elfldr, then exits.
    Needs root (raw sockets). Output is streamed straight to the terminal.
    """
    cmd = [
        sys.executable, exploit_py,
        "--iface", iface,
        "--target-ip", target_ip,
        "--firmware", firmware,
        "--payload", "relapse",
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
        return subprocess.run(cmd).returncode
    except FileNotFoundError:
        print(f"[!] exploit.py not found at: {exploit_py} (use --exploit-path)")
        return 1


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
                         args.firmware, args.verbose, args.ps5_ll)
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
    ap.add_argument("--iface", default="ens18", help="network interface facing the PS5 (L2)")
    ap.add_argument("--target-ip", default="10.0.0.101",
                    help="PS5 IP reachable over IPv4 (its DHCPv4 address; DHCPv6 is link-local)")
    ap.add_argument("--firmware", default=DEFAULT_FIRMWARE, help="PS5 firmware version")
    ap.add_argument("--ps5-ll", default="fe80::b61f:4dff:fe2f:ff33",
                    help="PS5 IPv6 link-local (filters foreign DHCPv6 Solicits)")
    ap.add_argument("--autoloader", default=os.path.join(script_dir, "autoloader.elf"),
                    help="itsPLK unified-autoloader .elf pushed after the exploit (default mode)")
    ap.add_argument("--use-config", action="store_true",
                    help="push payloads from a host-side --config list instead of autoloader.elf")
    ap.add_argument("--config", default=os.path.join(script_dir, "autoload.txt"),
                    help="autoload.txt-style payload list (only with --use-config)")
    ap.add_argument("--payload-dir", default=None,
                    help="directory containing the ELF files (default: directory of --config)")
    ap.add_argument("--exploit-path", default=os.path.join(script_dir, "ps5-blu-point", "exploit.py"),
                    help="path to ps5-blu-point/exploit.py")
    ap.add_argument("--elfldr-port", type=int, default=DEFAULT_ELFLODR_PORT,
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

    if args.payload_dir is None:
        args.payload_dir = os.path.dirname(os.path.abspath(args.config)) or script_dir

    steps = []
    if args.use_config:
        steps = parse_config(args.config, args.payload_dir)
        if not any(k == "file" for k, _ in steps):
            sys.exit("[!] no payload files listed in config")
    elif not os.path.isfile(args.autoloader):
        sys.exit(f"[!] autoloader not found: {args.autoloader} "
                 "(download ps5-unified-autoloader release, or use --use-config)")

    if args.dry_run:
        print_plan(steps, args)
        return 0

    attempt = 0
    while True:
        attempt += 1
        print(f"\n=== cycle {attempt} ===")
        if do_cycle(args, steps):
            print("\n*** done: all payloads pushed ***")
            return 0
        if not (args.loop or attempt <= args.retries):
            print("\n[-] cycle failed")
            return 1
        print("[*] retrying ...")
        time.sleep(2.0)


if __name__ == "__main__":
    sys.exit(main())