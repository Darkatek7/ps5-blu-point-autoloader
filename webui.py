#!/usr/bin/env python3
"""Optional, unauthenticated Web UI and process supervisor for blu_autoload.

Disabled unless WEBUI_ENABLED is 1/true/yes. Uses only the Python standard
library. Config is persisted as JSON under DATA_DIR.
"""

from __future__ import annotations

import argparse
import collections
import ipaddress
import json
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import blu_autoload

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "webui"
COLLECT_LOGS = APP_DIR / "scripts" / "collect_logs.py"
AUTOLOAD_SCRIPT = APP_DIR / "blu_autoload.py"

CONFIG_KEYS = (
    "IFACE",
    "TARGET_IP",
    "FIRMWARE",
    "PS5_MAC",
    "PS5_LL",
    "PAYLOAD",
    "RETRY_DELAY",
    "KASLR_SETTLE_US",
    "PAYLOAD_DELAY",
    "ELFLDR_PORT",
    "AUTO_START",
)

DEFAULTS = {
    "IFACE": blu_autoload.DEFAULT_IFACE,
    "TARGET_IP": blu_autoload.DEFAULT_TARGET_IP,
    "FIRMWARE": blu_autoload.DEFAULT_FIRMWARE,
    "PS5_MAC": "",
    "PS5_LL": "",
    "PAYLOAD": "relapse",
    "RETRY_DELAY": str(blu_autoload.DEFAULT_RETRY_DELAY),
    "KASLR_SETTLE_US": "0",
    "PAYLOAD_DELAY": str(blu_autoload.DEFAULT_PAYLOAD_DELAY),
    "ELFLDR_PORT": str(blu_autoload.DEFAULT_ELFLDR_PORT),
    "AUTO_START": "0",
}

TRUTHY = {"1", "true", "yes", "on"}
FALSY = {"0", "false", "no", "off", ""}
MAC_RE = re.compile(r"^([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$")
IFACE_RE = re.compile(r"^[A-Za-z0-9_.:-]+$")
PREFERRED_IFACE_PREFIXES = ("eth", "en", "end", "wlan")
LOG_RING_SIZE = 2000
SSE_KEEPALIVE_SEC = 15.0
STOP_TIMEOUT_SEC = 5.0
SUCCESS_RESTART_DELAY_SEC = 1.0


def env_value(name, default=None):
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def is_truthy(value) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in TRUTHY


def webui_enabled(value=None) -> bool:
    raw = env_value("WEBUI_ENABLED", "0") if value is None else value
    return str(raw).strip().lower() in {"1", "true", "yes"}


def default_data_dir() -> str:
    configured = env_value("DATA_DIR")
    if configured:
        return configured
    if os.path.isdir("/data") and os.access("/data", os.W_OK):
        return "/data"
    return str(Path.cwd() / "data")


def config_path(data_dir: str | None = None) -> Path:
    return Path(data_dir or default_data_dir()) / "webui-config.json"


def env_looks_configured() -> bool:
    keys = (
        "IFACE", "TARGET_IP", "FIRMWARE", "PS5_MAC", "PS5_LL", "PAYLOAD",
        "RETRY_DELAY", "KASLR_SETTLE_US", "PAYLOAD_DELAY", "ELFLDR_PORT",
    )
    return any(env_value(key) is not None for key in keys)


def default_auto_start() -> bool:
    for key in ("WEBUI_AUTO_START", "AUTO_START"):
        raw = env_value(key)
        if raw is not None:
            return is_truthy(raw)
    return env_looks_configured()


def seed_defaults_from_env() -> dict:
    cfg = dict(DEFAULTS)
    mapping = {
        "IFACE": ("IFACE",),
        "TARGET_IP": ("TARGET_IP",),
        "FIRMWARE": ("FIRMWARE", "PS5_FIRMWARE"),
        "PS5_MAC": ("PS5_MAC",),
        "PS5_LL": ("PS5_LL",),
        "PAYLOAD": ("PAYLOAD",),
        "RETRY_DELAY": ("RETRY_DELAY",),
        "KASLR_SETTLE_US": ("KASLR_SETTLE_US",),
        "PAYLOAD_DELAY": ("PAYLOAD_DELAY",),
        "ELFLDR_PORT": ("ELFLDR_PORT", "ELFDR_PORT"),
    }
    for key, env_names in mapping.items():
        for env_name in env_names:
            value = env_value(env_name)
            if value is not None:
                cfg[key] = value
                break
    cfg["AUTO_START"] = "1" if default_auto_start() else "0"
    return cfg


def normalize_config(raw: dict | None) -> dict:
    cfg = dict(DEFAULTS)
    if raw:
        for key in CONFIG_KEYS:
            if key in raw and raw[key] is not None:
                cfg[key] = raw[key]
    for key in CONFIG_KEYS:
        if key == "AUTO_START":
            cfg[key] = "1" if is_truthy(cfg[key]) else "0"
        else:
            cfg[key] = "" if cfg[key] is None else str(cfg[key]).strip()
    return cfg


def load_config(data_dir: str | None = None) -> dict:
    cfg = seed_defaults_from_env()
    path = config_path(data_dir)
    if path.is_file():
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            saved = None
        if isinstance(saved, dict):
            merged = dict(cfg)
            merged.update({k: saved[k] for k in CONFIG_KEYS if k in saved})
            cfg = merged
    return normalize_config(cfg)


def save_config(cfg: dict, data_dir: str | None = None) -> Path:
    path = config_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = normalize_config(cfg)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


def list_interfaces() -> list[str]:
    names = [name for name in blu_autoload.interface_names() if name and name != "lo"]

    def rank(name: str):
        for index, prefix in enumerate(PREFERRED_IFACE_PREFIXES):
            if name.startswith(prefix):
                return (0, index, name)
        return (1, 0, name)

    return sorted(names, key=rank)


def preferred_interface(interfaces: list[str] | None = None) -> str:
    names = list(interfaces if interfaces is not None else list_interfaces())
    if not names:
        return DEFAULTS["IFACE"]

    def rank(name: str):
        for index, prefix in enumerate(PREFERRED_IFACE_PREFIXES):
            if name.startswith(prefix):
                return (0, index, name)
        return (1, 0, name)

    return sorted(names, key=rank)[0]


def firmware_choices() -> dict:
    full, extra = blu_autoload.firmware_versions()
    return {"full": full, "scenet_only": extra}


def derive_link_local(mac: str) -> str | None:
    return blu_autoload.mac_to_link_local(mac)


def _parse_float(name: str, value: str, minimum: float | None = None) -> tuple[float | None, str | None]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None, f"{name} must be a number"
    if minimum is not None and number < minimum:
        return None, f"{name} must be >= {minimum:g}"
    return number, None


def _parse_int(name: str, value: str, minimum: int | None = None, maximum: int | None = None) -> tuple[int | None, str | None]:
    try:
        if isinstance(value, bool) or (isinstance(value, str) and not re.fullmatch(r"[+-]?\d+", value.strip())):
            raise ValueError
        number = int(value)
    except (TypeError, ValueError):
        return None, f"{name} must be an integer"
    if minimum is not None and number < minimum:
        return None, f"{name} must be >= {minimum}"
    if maximum is not None and number > maximum:
        return None, f"{name} must be <= {maximum}"
    return number, None


def validate_config(cfg: dict, *, require_iface_exists: bool = True) -> list[str]:
    """Return a list of human-readable validation errors (empty if valid)."""
    cfg = normalize_config(cfg)
    errors: list[str] = []

    iface = cfg["IFACE"]
    if not iface:
        errors.append("IFACE is required")
    elif not IFACE_RE.fullmatch(iface):
        errors.append(f"invalid IFACE: {iface!r}")
    elif require_iface_exists:
        try:
            socket.if_nametoindex(iface)
        except OSError:
            names = list_interfaces()
            hint = f" Available interfaces: {', '.join(names)}" if names else ""
            errors.append(f"interface {iface!r} does not exist.{hint}")

    try:
        ipaddress.IPv4Address(cfg["TARGET_IP"])
    except ValueError:
        errors.append(f"invalid TARGET_IP: {cfg['TARGET_IP']!r}")

    full, _ = blu_autoload.firmware_versions()
    if full and cfg["FIRMWARE"] not in full:
        errors.append(
            f"unknown firmware {cfg['FIRMWARE']!r}. Supported full-chain versions: {', '.join(full)}"
        )
    elif not cfg["FIRMWARE"]:
        errors.append("FIRMWARE is required")

    if cfg["PAYLOAD"] not in ("relapse",):
        errors.append(f"unknown payload {cfg['PAYLOAD']!r} (supported: relapse)")

    if cfg["PS5_MAC"]:
        if not MAC_RE.fullmatch(cfg["PS5_MAC"]) or not derive_link_local(cfg["PS5_MAC"]):
            errors.append(f"invalid PS5_MAC: {cfg['PS5_MAC']!r} (expected aa:bb:cc:dd:ee:ff)")

    if cfg["PS5_LL"]:
        try:
            addr = ipaddress.IPv6Address(cfg["PS5_LL"])
            if not addr.is_link_local:
                errors.append(f"PS5_LL must be an IPv6 link-local address, got {cfg['PS5_LL']!r}")
        except ValueError:
            errors.append(f"invalid PS5_LL: {cfg['PS5_LL']!r}")

    _, err = _parse_float("RETRY_DELAY", cfg["RETRY_DELAY"], minimum=0)
    if err:
        errors.append(err)
    _, err = _parse_int("KASLR_SETTLE_US", cfg["KASLR_SETTLE_US"], minimum=0)
    if err:
        errors.append(err)
    _, err = _parse_float("PAYLOAD_DELAY", cfg["PAYLOAD_DELAY"], minimum=0)
    if err:
        errors.append(err)
    _, err = _parse_int("ELFLDR_PORT", cfg["ELFLDR_PORT"], minimum=1, maximum=65535)
    if err:
        errors.append(err)

    auto = str(cfg["AUTO_START"]).strip().lower()
    if auto not in TRUTHY | FALSY | {"1", "0"}:
        errors.append("AUTO_START must be a boolean (1/0, true/false, yes/no)")

    return errors


DNS_CONFIG_PATH = os.environ.get("DNS_CONFIG_PATH", "/dns/dnsmasq.conf")
DNS_CONTAINER = os.environ.get("DNS_CONTAINER", "ps5-dns")


def _dns_reload():
    """Signal dnsmasq to reload its config via Docker API socket."""
    import http.client
    try:
        conn = http.client.HTTPConnection("localhost")
        conn.sock = __import__("socket").socket(__import__("socket").AF_UNIX, __import__("socket").SOCK_STREAM)
        conn.sock.connect("/var/run/docker.sock")
        conn.request("POST", f"/containers/{DNS_CONTAINER}/kill?signal=HUP")
        resp = conn.getresponse()
        resp.read()
        conn.close()
    except Exception:
        pass


def _dns_read():
    try:
        raw = open(DNS_CONFIG_PATH).read()
    except FileNotFoundError:
        raw = ""
    upstreams, blocked, exceptions, redirects = [], [], [], []
    descs = {}
    seen_blocked = set()
    seen_redirect = set()
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        desc = ""
        if " # " in line:
            line, desc = line.split(" # ", 1)
            line = line.strip()
        if line.startswith("server=/"):
            parts = line.split("/")
            if len(parts) >= 2:
                exceptions.append(parts[1])
                if desc:
                    descs[parts[1]] = desc
        elif line.startswith("server="):
            upstreams.append(line.split("=", 1)[1])
        elif line.startswith("address=/"):
            parts = line.split("/")
            if len(parts) >= 3:
                domain = parts[1]
                ip = parts[2]
                if ip in ("0.0.0.0", "::"):
                    if domain not in seen_blocked:
                        seen_blocked.add(domain)
                        blocked.append(domain)
                        if desc:
                            descs[domain] = desc
                else:
                    if domain not in seen_redirect:
                        seen_redirect.add(domain)
                        redirects.append({"domain": domain, "ip": ip})
                        if desc:
                            descs[domain] = desc
    return {
        "structured": {"upstreams": upstreams, "blocked": blocked, "exceptions": exceptions, "redirects": redirects},
        "descriptions": descs,
        "raw": raw,
    }


def _dns_write(payload):
    mode = payload.get("mode", "structured")
    if mode == "raw":
        raw = payload.get("raw", "")
        tmp = DNS_CONFIG_PATH + ".tmp"
        with open(tmp, "w") as f:
            f.write(raw)
        os.rename(tmp, DNS_CONFIG_PATH)
        _dns_reload()
        return {"ok": True}

    cfg = payload.get("structured", {})
    upstreams = cfg.get("upstreams", ["1.1.1.1", "8.8.8.8"])
    blocked = cfg.get("blocked", [])
    exceptions = cfg.get("exceptions", [])
    redirects = cfg.get("redirects", [])

    lines = ["# PS5 DNS blocking rules (replaces nanoDNS)", "port=53", "no-resolv", "no-daemon", "log-facility=-", ""]
    for u in upstreams:
        lines.append(f"server={u}")
    descs = payload.get("descriptions", {})
    lines.append("")
    lines.append("# Blocked domains")
    for d in blocked:
        if isinstance(d, dict):
            d = d.get("domain", d)
        desc = descs.get(d, "")
        comment = f" # {desc}" if desc else ""
        lines.append(f"address=/{d}/0.0.0.0{comment}")
        lines.append(f"address=/{d}/::")
    if redirects:
        lines.append("")
        lines.append("# Redirects (domain → custom IP)")
        for r in redirects:
            if isinstance(r, dict):
                domain = r.get("domain", "")
                ip = r.get("ip", "127.0.0.1")
            else:
                domain, ip = r, "127.0.0.1"
            desc = descs.get(domain, "")
            comment = f" # {desc}" if desc else ""
            lines.append(f"address=/{domain}/{ip}{comment}")
    lines.append("")
    lines.append("# Exceptions (forwarded normally)")
    upstream = upstreams[0] if upstreams else "1.1.1.1"
    for e in exceptions:
        if isinstance(e, dict):
            e = e.get("domain", e)
        desc = descs.get(e, "")
        comment = f" # {desc}" if desc else ""
        lines.append(f"server=/{e}/{upstream}{comment}")
    lines.append("")
    lines.append("cache-size=1000")

    tmp = DNS_CONFIG_PATH + ".tmp"
    with open(tmp, "w") as f:
        f.write("\n".join(lines) + "\n")
    os.rename(tmp, DNS_CONFIG_PATH)
    _dns_reload()
    return {"ok": True}


class RingLog:
    def __init__(self, maxlen: int = LOG_RING_SIZE):
        self.maxlen = maxlen
        self._buf: collections.deque[dict] = collections.deque(maxlen=maxlen)
        self._seq = 0
        self._cv = threading.Condition()

    def append(self, line: str, source: str = "daemon") -> dict:
        text = line.rstrip("\n")
        with self._cv:
            self._seq += 1
            entry = {"seq": self._seq, "ts": time.time(), "source": source, "line": text}
            self._buf.append(entry)
            self._cv.notify_all()
            print(text, flush=True)
            return entry

    def snapshot(self) -> list[dict]:
        with self._cv:
            return list(self._buf)

    def clear(self) -> None:
        with self._cv:
            self._buf.clear()
            self._cv.notify_all()

    def wait_after(self, seq: int, timeout: float) -> list[dict]:
        deadline = time.time() + timeout
        with self._cv:
            while True:
                fresh = [item for item in self._buf if item["seq"] > seq]
                if fresh:
                    return fresh
                remaining = deadline - time.time()
                if remaining <= 0:
                    return []
                self._cv.wait(remaining)

    @property
    def last_seq(self) -> int:
        with self._cv:
            return self._seq


class Supervisor:
    def __init__(self, logs: RingLog, app_dir: Path | None = None, autoload_script: Path | None = None):
        self.logs = logs
        self.app_dir = Path(app_dir or APP_DIR)
        self.autoload_script = Path(autoload_script or (self.app_dir / "blu_autoload.py"))
        self._lock = threading.RLock()
        self._proc: subprocess.Popen | None = None
        self._pgid: int | None = None
        self._thread: threading.Thread | None = None
        self._stop_requested = False
        self._config: dict = dict(DEFAULTS)
        self.state = "stopped"
        self.last_exit_code: int | None = None
        self.last_error: str | None = None
        self.started_at: float | None = None
        self.pid: int | None = None

    def status(self) -> dict:
        with self._lock:
            running = self._proc is not None and self._proc.poll() is None
            return {
                "state": self.state,
                "running": running,
                "pid": self.pid if running else None,
                "last_exit_code": self.last_exit_code,
                "last_error": self.last_error,
                "started_at": self.started_at,
                "auto_start": is_truthy(self._config.get("AUTO_START")),
            }

    def set_config(self, cfg: dict) -> None:
        with self._lock:
            self._config = normalize_config(cfg)

    def start(self, cfg: dict | None = None) -> dict:
        with self._lock:
            if cfg is not None:
                self._config = normalize_config(cfg)
            if self._thread and self._thread.is_alive() and not self._stop_requested:
                return self.status()
            errors = validate_config(self._config, require_iface_exists=True)
            if errors:
                self.state = "config_error"
                self.last_exit_code = blu_autoload.EXIT_CONFIG
                self.last_error = "; ".join(errors)
                self.logs.append(f"[!] configuration error: {self.last_error}", source="supervisor")
                return self.status()
            self._stop_requested = False
            self.state = "starting"
            self.last_error = None
            self.started_at = time.time()
            self._thread = threading.Thread(target=self._run_loop, name="autoload-supervisor", daemon=True)
            self._thread.start()
            return self.status()

    def stop(self, timeout: float = STOP_TIMEOUT_SEC) -> dict:
        thread = None
        with self._lock:
            self._stop_requested = True
            self._terminate_locked()
            thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=timeout + 1)
        with self._lock:
            if self.state not in {"config_error"}:
                self.state = "stopped"
            self.pid = None
            self._proc = None
            self._pgid = None
            return self.status()

    def restart(self, cfg: dict | None = None) -> dict:
        self.stop()
        return self.start(cfg)

    def dry_run(self, cfg: dict | None = None) -> dict:
        config = normalize_config(cfg if cfg is not None else self._config)
        errors = validate_config(config, require_iface_exists=False)
        if errors:
            return {"ok": False, "exit_code": blu_autoload.EXIT_CONFIG, "output": "", "errors": errors}
        cmd = [sys.executable, "-u", str(self.autoload_script), "--dry-run"]
        env = self._child_env(config)
        self.logs.append("[*] dry-run: " + " ".join(cmd), source="supervisor")
        try:
            proc = subprocess.run(
                cmd, cwd=str(self.app_dir), env=env, capture_output=True, text=True, timeout=30,
            )
        except subprocess.TimeoutExpired:
            output = "[!] dry-run timed out"
            self.logs.append(output, source="supervisor")
            return {"ok": False, "exit_code": 1, "output": output, "errors": ["dry-run timed out"]}
        output = ((proc.stdout or "") + (proc.stderr or "")).rstrip()
        for line in output.splitlines() or ["(no output)"]:
            self.logs.append(line, source="dry-run")
        self.logs.append(f"[*] dry-run exited with code {proc.returncode}", source="supervisor")
        return {
            "ok": proc.returncode == 0,
            "exit_code": proc.returncode,
            "output": output,
            "errors": [] if proc.returncode == 0 else [f"dry-run exited with code {proc.returncode}"],
        }

    def shutdown(self) -> None:
        self.stop()

    def _child_env(self, cfg: dict) -> dict:
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        for key in CONFIG_KEYS:
            if key == "AUTO_START":
                continue
            env[key] = str(cfg.get(key, ""))
        return env

    def _run_loop(self) -> None:
        while True:
            with self._lock:
                if self._stop_requested:
                    self.state = "stopped"
                    return
                cfg = dict(self._config)
            rc = self._run_once(cfg)
            with self._lock:
                self.last_exit_code = rc
                if self._stop_requested:
                    self.state = "stopped"
                    self.pid = None
                    return
                if rc == blu_autoload.EXIT_CONFIG:
                    self.state = "config_error"
                    self.last_error = "blu_autoload.py exited with code 2 (configuration error)"
                    self.logs.append(
                        "[-] Configuration error (exit 2). Fix the settings and start again.",
                        source="supervisor",
                    )
                    self.pid = None
                    return
                if rc == blu_autoload.EXIT_OK:
                    self.state = "succeeded"
                    self.logs.append("[*] cycle succeeded; waiting for the next boot", source="supervisor")
                else:
                    self.state = "retrying"
                    self.logs.append(f"[*] blu_autoload.py exited with code {rc}; restarting", source="supervisor")
            time.sleep(SUCCESS_RESTART_DELAY_SEC)

    def _run_once(self, cfg: dict) -> int:
        cmd = [sys.executable, "-u", str(self.autoload_script), "--loop"]
        env = self._child_env(cfg)
        self.logs.append("[*] starting: " + " ".join(cmd), source="supervisor")
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(self.app_dir),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                start_new_session=True,
            )
        except OSError as exc:
            self.logs.append(f"[!] failed to start blu_autoload.py: {exc}", source="supervisor")
            return blu_autoload.EXIT_CONFIG

        with self._lock:
            self._proc = proc
            self.pid = proc.pid
            try:
                self._pgid = os.getpgid(proc.pid)
            except OSError:
                self._pgid = proc.pid
            self.state = "running"

        assert proc.stdout is not None
        try:
            for line in proc.stdout:
                self.logs.append(line, source="daemon")
        except Exception as exc:  # noqa: BLE001 - keep supervisor alive
            self.logs.append(f"[!] log reader error: {exc}", source="supervisor")
        finally:
            try:
                proc.stdout.close()
            except OSError:
                pass
        rc = proc.wait()
        with self._lock:
            if self._proc is proc:
                self._proc = None
                self.pid = None
        self.logs.append(f"[*] blu_autoload.py exited with code {rc}", source="supervisor")
        return rc

    def _terminate_locked(self) -> None:
        proc = self._proc
        pgid = self._pgid
        if proc is None:
            return
        self.logs.append("[*] stopping blu_autoload.py process group", source="supervisor")
        self._kill_group(pgid, proc.pid, signal.SIGTERM)
        try:
            proc.wait(timeout=STOP_TIMEOUT_SEC)
        except subprocess.TimeoutExpired:
            self.logs.append("[!] process did not exit; sending SIGKILL", source="supervisor")
            self._kill_group(pgid, proc.pid, signal.SIGKILL)
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass

    @staticmethod
    def _kill_group(pgid: int | None, pid: int, sig: int) -> None:
        try:
            if pgid:
                os.killpg(pgid, sig)
            else:
                os.kill(pid, sig)
        except ProcessLookupError:
            pass
        except OSError:
            try:
                os.kill(pid, sig)
            except OSError:
                pass


def _load_collect_logs():
    if not COLLECT_LOGS.is_file():
        return None
    import importlib.util
    spec = importlib.util.spec_from_file_location("collect_logs", COLLECT_LOGS)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def build_diagnostic_report(cfg: dict, logs: RingLog) -> str:
    cfg = normalize_config(cfg)
    collect = _load_collect_logs()
    report = ""
    if COLLECT_LOGS.is_file():
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "report.md"
            cmd = [
                sys.executable, str(COLLECT_LOGS),
                "--iface", cfg["IFACE"] or "eth0",
                "--target-ip", cfg["TARGET_IP"] or "10.77.0.2",
                "--firmware", cfg["FIRMWARE"] or "13.00",
                "--output", str(out_path),
            ]
            try:
                subprocess.run(cmd, cwd=str(APP_DIR), capture_output=True, text=True, timeout=45)
            except (OSError, subprocess.TimeoutExpired):
                pass
            if out_path.is_file():
                report = out_path.read_text(encoding="utf-8", errors="replace")
    if not report and collect is not None:
        try:
            report = collect.build_report(
                "ps5-autoload", cfg["IFACE"], cfg["TARGET_IP"], cfg["FIRMWARE"], 200, False,
            )
        except Exception as exc:  # noqa: BLE001
            report = f"# Diagnostic report\n\nCollector failed: {exc}\n"
    if not report:
        report = "# PS5 blu-point autoloader diagnostic report\n\nCollector script was not available.\n"

    extra = ["", "## Web UI supervisor logs", "```text"]
    snapshot = logs.snapshot()
    if snapshot:
        extra.extend(item["line"] for item in snapshot)
    else:
        extra.append("(no supervisor logs)")
    extra += ["```", ""]
    report = report.rstrip() + "\n" + "\n".join(extra)
    if collect is not None:
        try:
            report = collect.anonymize_text(report)
        except Exception:
            pass
    return report


class WebUIApp:
    def __init__(
        self,
        data_dir: str | None = None,
        app_dir: Path | None = None,
        autoload_script: Path | None = None,
        host: str | None = None,
        port: int | None = None,
    ):
        self.app_dir = Path(app_dir or APP_DIR)
        self.data_dir = data_dir or default_data_dir()
        Path(self.data_dir).mkdir(parents=True, exist_ok=True)
        self.host = host if host is not None else env_value("WEBUI_HOST", "0.0.0.0")
        self.port = int(port if port is not None else env_value("WEBUI_PORT", "9055"))
        self.logs = RingLog()
        self.supervisor = Supervisor(self.logs, app_dir=self.app_dir, autoload_script=autoload_script)
        self.config = load_config(self.data_dir)
        saved_exists = config_path(self.data_dir).is_file()
        if not self.config.get("IFACE"):
            detected = preferred_interface()
            if detected:
                self.config["IFACE"] = detected
        elif not saved_exists:
            try:
                socket.if_nametoindex(self.config["IFACE"])
            except OSError:
                detected = preferred_interface()
                if detected:
                    self.config["IFACE"] = detected
        self.supervisor.set_config(self.config)
        self.httpd: ThreadingHTTPServer | None = None
        self._shutdown = threading.Event()

    def maybe_auto_start(self) -> None:
        if is_truthy(self.config.get("AUTO_START")):
            self.logs.append("[*] AUTO_START enabled; starting blu_autoload.py --loop", source="supervisor")
            self.supervisor.start(self.config)

    def save_config(self, raw: dict) -> tuple[dict | None, list[str]]:
        cfg = normalize_config({**self.config, **(raw or {})})
        errors = validate_config(cfg, require_iface_exists=False)
        if errors:
            return None, errors
        save_config(cfg, self.data_dir)
        self.config = cfg
        self.supervisor.set_config(cfg)
        return cfg, []

    def meta(self) -> dict:
        interfaces = list_interfaces()
        firmware = firmware_choices()
        derived = derive_link_local(self.config.get("PS5_MAC") or "")
        return {
            "config": self.config,
            "interfaces": interfaces,
            "preferred_iface": preferred_interface(interfaces),
            "firmware": firmware["full"],
            "firmware_scenet_only": firmware["scenet_only"],
            "derived_ps5_ll": derived,
            "status": self.supervisor.status(),
            "data_dir": self.data_dir,
            "config_path": str(config_path(self.data_dir)),
            "webui": {
                "host": self.host,
                "port": self.port,
                "auth": False,
            },
        }

    def make_handler(self):
        app = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt, *args):
                return

            def _send(self, code: int, body: bytes, content_type: str, extra_headers: dict | None = None):
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                if extra_headers:
                    for key, value in extra_headers.items():
                        self.send_header(key, value)
                self.end_headers()
                self.wfile.write(body)

            def _json(self, code: int, payload: dict):
                body = json.dumps(payload).encode("utf-8")
                self._send(code, body, "application/json; charset=utf-8")

            def _read_json(self) -> dict:
                length = int(self.headers.get("Content-Length") or "0")
                if length <= 0:
                    return {}
                if length > 1_000_000:
                    raise ValueError("request body too large")
                raw = self.rfile.read(length)
                if not raw:
                    return {}
                data = json.loads(raw.decode("utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("JSON object required")
                return data

            def _serve_static(self, rel: str):
                if rel in {"", "/"}:
                    rel = "index.html"
                rel = rel.lstrip("/")
                if ".." in Path(rel).parts:
                    self._json(400, {"error": "invalid path"})
                    return
                path = (STATIC_DIR / rel).resolve()
                try:
                    path.relative_to(STATIC_DIR.resolve())
                except ValueError:
                    self._json(400, {"error": "invalid path"})
                    return
                if not path.is_file():
                    self._json(404, {"error": "not found"})
                    return
                suffix = path.suffix.lower()
                types = {
                    ".html": "text/html; charset=utf-8",
                    ".css": "text/css; charset=utf-8",
                    ".js": "application/javascript; charset=utf-8",
                    ".svg": "image/svg+xml",
                    ".ico": "image/x-icon",
                }
                self._send(200, path.read_bytes(), types.get(suffix, "application/octet-stream"))

            def do_GET(self):
                parsed = urlparse(self.path)
                path = parsed.path
                query = parse_qs(parsed.query)

                if path == "/api/health":
                    self._json(200, {"ok": True})
                    return
                if path == "/api/status":
                    self._json(200, app.supervisor.status())
                    return
                if path == "/api/config":
                    self._json(200, app.meta())
                    return
                if path == "/api/interfaces":
                    names = list_interfaces()
                    self._json(200, {"interfaces": names, "preferred_iface": preferred_interface(names)})
                    return
                if path == "/api/firmware":
                    self._json(200, firmware_choices())
                    return
                if path == "/api/mac-preview":
                    mac = (query.get("mac") or [""])[0]
                    derived = derive_link_local(mac) if mac else None
                    self._json(200, {"mac": mac, "ps5_ll": derived, "ok": bool(derived) or not mac})
                    return
                if path == "/api/logs":
                    self._json(200, {"logs": app.logs.snapshot(), "last_seq": app.logs.last_seq})
                    return
                if path == "/api/logs/stream":
                    self._sse_logs()
                    return
                if path == "/api/dns/config":
                    self._json(200, _dns_read())
                    return
                if path.startswith("/api/"):
                    self._json(404, {"error": "not found"})
                    return
                self._serve_static(path)

            def do_POST(self):
                parsed = urlparse(self.path)
                path = parsed.path
                try:
                    payload = self._read_json()
                except (ValueError, json.JSONDecodeError) as exc:
                    self._json(400, {"error": str(exc)})
                    return

                if path == "/api/config":
                    cfg, errors = app.save_config(payload.get("config", payload))
                    if errors:
                        self._json(400, {"ok": False, "errors": errors})
                        return
                    self._json(200, {"ok": True, "config": cfg, "status": app.supervisor.status()})
                    return
                if path == "/api/start":
                    incoming = payload.get("config")
                    if incoming:
                        cfg, errors = app.save_config(incoming)
                        if errors:
                            self._json(400, {"ok": False, "errors": errors})
                            return
                    status = app.supervisor.start(app.config)
                    code = 409 if status["state"] == "config_error" else 200
                    self._json(code, {"ok": status["state"] != "config_error", "status": status,
                                      "errors": [status["last_error"]] if status.get("last_error") else []})
                    return
                if path == "/api/stop":
                    self._json(200, {"ok": True, "status": app.supervisor.stop()})
                    return
                if path == "/api/restart":
                    incoming = payload.get("config")
                    if incoming:
                        cfg, errors = app.save_config(incoming)
                        if errors:
                            self._json(400, {"ok": False, "errors": errors})
                            return
                    status = app.supervisor.restart(app.config)
                    code = 409 if status["state"] == "config_error" else 200
                    self._json(code, {"ok": status["state"] != "config_error", "status": status})
                    return
                if path == "/api/save-restart":
                    cfg, errors = app.save_config(payload.get("config", payload))
                    if errors:
                        self._json(400, {"ok": False, "errors": errors})
                        return
                    status = app.supervisor.restart(cfg)
                    code = 409 if status["state"] == "config_error" else 200
                    self._json(code, {"ok": status["state"] != "config_error", "config": cfg, "status": status})
                    return
                if path == "/api/dry-run":
                    incoming = payload.get("config", payload) if payload else app.config
                    cfg = normalize_config({**app.config, **incoming}) if incoming else app.config
                    result = app.supervisor.dry_run(cfg)
                    self._json(200 if result["ok"] else 400, result)
                    return
                if path == "/api/logs/clear":
                    app.logs.clear()
                    self._json(200, {"ok": True})
                    return
                if path == "/api/dns/config":
                    result = _dns_write(payload)
                    self._json(200, result)
                    return
                if path == "/api/diagnostics":
                    try:
                        report = build_diagnostic_report(app.config, app.logs)
                    except Exception as exc:  # noqa: BLE001
                        self._json(500, {"ok": False, "error": str(exc)})
                        return
                    self._json(200, {"ok": True, "report": report, "anonymized": True})
                    return
                self._json(404, {"error": "not found"})

            def do_PUT(self):
                if urlparse(self.path).path == "/api/config":
                    self.do_POST()
                    return
                self._json(404, {"error": "not found"})

            def _sse_logs(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.send_header("X-Accel-Buffering", "no")
                self.end_headers()
                last = 0
                try:
                    snapshot = app.logs.snapshot()
                    hello = json.dumps({"type": "snapshot", "logs": snapshot, "status": app.supervisor.status()})
                    self.wfile.write(f"event: snapshot\ndata: {hello}\n\n".encode("utf-8"))
                    self.wfile.flush()
                    if snapshot:
                        last = snapshot[-1]["seq"]
                    while not app._shutdown.is_set():
                        fresh = app.logs.wait_after(last, SSE_KEEPALIVE_SEC)
                        if not fresh:
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                            status = json.dumps({"type": "status", "status": app.supervisor.status()})
                            self.wfile.write(f"event: status\ndata: {status}\n\n".encode("utf-8"))
                            self.wfile.flush()
                            continue
                        for item in fresh:
                            payload = json.dumps({"type": "log", **item})
                            self.wfile.write(f"id: {item['seq']}\nevent: log\ndata: {payload}\n\n".encode("utf-8"))
                            last = item["seq"]
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    return

        return Handler

    def serve_forever(self) -> None:
        handler = self.make_handler()
        self.httpd = ThreadingHTTPServer((self.host, self.port), handler)
        self.httpd.daemon_threads = True
        bound_host, bound_port = self.httpd.server_address[:2]
        self.logs.append(
            f"[*] Web UI listening on http://{bound_host}:{bound_port} "
            "(no authentication; trusted LAN only)",
            source="supervisor",
        )
        self.maybe_auto_start()
        try:
            self.httpd.serve_forever(poll_interval=0.3)
        finally:
            self.supervisor.shutdown()
            self.httpd.server_close()

    def start_background(self) -> ThreadingHTTPServer:
        handler = self.make_handler()
        self.httpd = ThreadingHTTPServer((self.host, self.port), handler)
        self.httpd.daemon_threads = True
        thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True)
        thread.start()
        self._server_thread = thread
        return self.httpd

    def stop_background(self) -> None:
        self._shutdown.set()
        self.supervisor.shutdown()
        if self.httpd is not None:
            self.httpd.shutdown()
            self.httpd.server_close()


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Optional PS5 blu-point autoloader Web UI")
    parser.add_argument("--host", default=env_value("WEBUI_HOST", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(env_value("WEBUI_PORT", "9055")))
    parser.add_argument("--data-dir", default=default_data_dir())
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    app = WebUIApp(data_dir=args.data_dir, host=args.host, port=args.port)

    def handle_signal(signum, _frame):
        app.logs.append(f"[*] received signal {signum}; shutting down", source="supervisor")
        app._shutdown.set()
        if app.httpd is not None:
            threading.Thread(target=app.httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)
    app.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
