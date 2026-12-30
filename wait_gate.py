#!/usr/bin/env python3
"""
wait_gate.py — blocks until the PS5 is reachable AND its post-exploit
web server (port 8084 by default) is NOT already up.

Exit 0  -> conditions met, caller should launch the exploit now.
Loops forever (prints status on state changes only) otherwise.
"""

import argparse
import os
import socket
import struct
import sys
import time


def checksum(data):
    if len(data) % 2:
        data += b"\x00"
    s = sum((data[i] << 8) + data[i + 1] for i in range(0, len(data), 2))
    s = (s >> 16) + (s & 0xFFFF)
    s += s >> 16
    return ~s & 0xFFFF


def ping(dst, timeout=1.0):
    """Minimal ICMP echo. Returns True/False, or None if raw sockets are unavailable."""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_RAW, socket.IPPROTO_ICMP)
    except PermissionError:
        return None
    sock.settimeout(timeout)
    pid = os.getpid() & 0xFFFF
    header = struct.pack("!BBHHH", 8, 0, 0, pid, 1)
    payload = b"ps5-gate"
    chksum = checksum(header + payload)
    header = struct.pack("!BBHHH", 8, 0, chksum, pid, 1)
    try:
        sock.sendto(header + payload, (dst, 0))
        start = time.time()
        while time.time() - start < timeout:
            data, _ = sock.recvfrom(1024)
            icmp = data[20:28]
            type_, _, _, rpid, _ = struct.unpack("!BBHHH", icmp)
            if type_ == 0 and rpid == pid:
                return True
        return False
    except OSError:
        return False
    finally:
        sock.close()


def port_open(ip, port, timeout=1.5):
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target-ip", required=True)
    ap.add_argument("--http-port", type=int, default=8084)
    ap.add_argument("--poll-interval", type=float, default=5.0)
    ap.add_argument("--ping-timeout", type=float, default=1.0)
    args = ap.parse_args()

    said_down = said_webup = False
    while True:
        alive = ping(args.target_ip, timeout=args.ping_timeout)
        if alive is None:
            # no raw-socket permission (shouldn't happen: container is privileged) ->
            # fall back to "assume reachable", only the port-8084 check still gates.
            alive = True

        if not alive:
            if not said_down:
                print(f"[gate] PS5 ({args.target_ip}) unreachable (ping) — waiting...")
                said_down = True
            said_webup = False
            time.sleep(args.poll_interval)
            continue

        said_down = False
        if port_open(args.target_ip, args.http_port, timeout=args.ping_timeout):
            if not said_webup:
                print(f"[gate] PS5 web UI already up on :{args.http_port} — exploit not needed, waiting...")
                said_webup = True
            time.sleep(args.poll_interval)
            continue

        print(f"[gate] PS5 reachable, :{args.http_port} closed -> proceeding with exploit")
        return 0


if __name__ == "__main__":
    sys.exit(main())