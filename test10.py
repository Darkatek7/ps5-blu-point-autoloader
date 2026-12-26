#!/usr/bin/env python3
"""10x full cycle test: power off -> normal boot (MCP) -> wait for ftpsrv.
Logs per-cycle result + failure stage from docker logs.

Configuration via environment (12-factor):
    PS5_MCP_SERVER  path to the ps5-mcp server package (required)
    PS5_IP          PS5 IPv4 address (required)
    LOG_DIR         directory for the per-run test log (default /var/log/ps5-blu-point)
"""
import socket, subprocess, sys, time, os

PS5_MCP_SERVER = os.environ.get("PS5_MCP_SERVER")
if not PS5_MCP_SERVER:
    sys.exit("[!] set PS5_MCP_SERVER (path to the ps5-mcp server package)")
sys.path.insert(0, PS5_MCP_SERVER)

IP = os.environ.get("PS5_IP", "")
if not IP:
    sys.exit("[!] set PS5_IP")
os.environ.setdefault("PS5_HA_SSH_HOST", "homeassistant-rpi")
from ps5mcp import tools  # noqa: E402

LOG_DIR = os.environ.get("LOG_DIR", "/var/log/ps5-blu-point")
os.makedirs(LOG_DIR, exist_ok=True)
LOG = os.path.join(LOG_DIR, "test10.log")

def log(msg):
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    with open(LOG, "a") as f:
        f.write(line + "\n")

def port_open(port, timeout=2):
    try:
        with socket.create_connection((IP, port), timeout=timeout):
            return True
    except OSError:
        return False

def docker_tail(n=40):
    out = subprocess.run(["docker", "logs", "--tail", str(n), "ps5-autoload"],
                         capture_output=True, text=True).stdout
    return out

def classify(logs):
    for stage in ["RELAPSE: DONE", "done: all payloads", "Echo failed",
                  "Connection reset", "timed out", "KASLR leak", "GOT leak failed",
                  "ASLR bypass failed", "Echo:", "kernel_base"]:
        if stage in logs:
            return stage
    return "unknown"

results = []
open(LOG, "w").close()
for i in range(1, 11):
    t0 = time.time()
    log(f"=== TEST {i}/10 ===")
    try:
        if tools.power_state() == "on":
            tools.ps5_power_off(confirm=True)
            log("  powered off")
    except Exception as e:
        log(f"  power_off: {e}")
    try:
        msg = tools.ps5_boot_normal(timeout_s=90)
        log(f"  boot: {msg}")
    except Exception as e:
        log(f"  boot FAILED: {e}")
        results.append((i, "BOOT-FAIL", round(time.time() - t0, 1), ""))
        continue
    # wait for ftpsrv up to 150 s
    ok = False
    for w in range(150):
        if port_open(2121):
            ok = True
            log(f"  ftpsrv UP after {w}s")
            break
        time.sleep(1)
    logs = docker_tail(60)
    stage = classify(logs)
    if ok:
        results.append((i, "OK", round(time.time() - t0, 1), stage))
        log(f"  RESULT {i}: OK in {time.time()-t0:.0f}s (stage: {stage})")
    else:
        results.append((i, "FAIL", round(time.time() - t0, 1), stage))
        log(f"  RESULT {i}: FAIL in {time.time()-t0:.0f}s (stage: {stage})")
        # show last interesting lines
        for ln in logs.splitlines():
            if any(k in ln for k in ["[-]", "[+]", "Exploit time", "cycle"]):
                log(f"    {ln.strip()}")
    time.sleep(3)

log("=== SUMMARY ===")
for r in results:
    log(f"  test {r[0]}: {r[1]} ({r[2]}s) stage={r[3]}")
ok_n = sum(1 for r in results if r[1] == "OK")
log(f"  {ok_n}/10 OK")
