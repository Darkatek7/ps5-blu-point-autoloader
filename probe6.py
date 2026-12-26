#!/usr/bin/env python3
import subprocess, sys, time, os

# Configuration via environment (12-factor); see README.md "Configuration".
#   PS5_MCP_SERVER  path to the ps5-mcp server package
#   PS5_IP          PS5 IPv4 address
#   PS5_HA_SSH_HOST Home Assistant SSH host used by the MCP tools
PS5_MCP_SERVER = os.environ.get("PS5_MCP_SERVER")
if not PS5_MCP_SERVER:
    sys.exit("[!] set PS5_MCP_SERVER (path to the ps5-mcp server package)")
sys.path.insert(0, PS5_MCP_SERVER)

PS5_IP = os.environ.get("PS5_IP", "")
os.environ.setdefault("PS5_HA_SSH_HOST", "homeassistant-rpi")
from ps5mcp import tools

def port_open(p):
    import socket
    try:
        with socket.create_connection((PS5_IP, p), timeout=2): return True
    except OSError: return False

for i in range(1, 7):
    print(f"--- boot {i} ---", flush=True)
    try:
        if tools.power_state() == "on":
            tools.ps5_power_off(confirm=True)
    except Exception as e:
        print("  power_off:", e, flush=True)
    try:
        print(" ", tools.ps5_boot_normal(timeout_s=90), flush=True)
    except Exception as e:
        print("  boot FAIL:", e, flush=True)
        continue
    ok = False
    for w in range(120):
        if port_open(2121): ok = True; break
        time.sleep(1)
    logs = subprocess.run(["docker", "logs", "--tail", "120", "ps5-autoload"],
                          capture_output=True, text=True).stdout
    for ln in logs.splitlines():
        if "leak bk" in ln or "chunk_off" in ln or "Exploit time" in ln or "done: all" in ln:
            print("   ", ln.strip(), flush=True)
    print(f"  => {'OK' if ok else 'FAIL'}", flush=True)
    time.sleep(3)
