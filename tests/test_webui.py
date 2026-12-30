import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import blu_autoload  # noqa: E402
import webui  # noqa: E402


def first_iface():
    names = webui.list_interfaces()
    if names:
        return names[0]
    all_names = [name for name in blu_autoload.interface_names() if name != "lo"]
    return all_names[0] if all_names else "lo"


def http_json(url, method="GET", payload=None, timeout=10):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8")
            return resp.status, json.loads(body) if body else {}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8")
        parsed = json.loads(body) if body else {}
        return exc.code, parsed


FAKE_AUTOLOAD = r'''#!/usr/bin/env python3
import os, sys, time
if "--dry-run" in sys.argv:
    print("Target: dry-run-ok")
    print("Interface: fake")
    sys.exit(0)
print("=== cycle 1 ===", flush=True)
print("[*] fake autoload running", flush=True)
code = os.environ.get("FAKE_EXIT")
if code is not None:
    sys.exit(int(code))
while True:
    time.sleep(0.1)
'''


class ConfigTests(unittest.TestCase):
    def test_webui_enabled_values(self):
        for value in ("1", "true", "TRUE", "Yes", "yes"):
            self.assertTrue(webui.webui_enabled(value), value)
        for value in ("0", "false", "no", "", "maybe"):
            self.assertFalse(webui.webui_enabled(value), value)

    def test_seed_defaults_from_env(self):
        env = {
            "IFACE": "eth9",
            "TARGET_IP": "192.0.2.10",
            "FIRMWARE": "12.00",
            "PS5_MAC": "02:00:5e:00:53:01",
            "RETRY_DELAY": "4",
            "ELFLDR_PORT": "9021",
            "WEBUI_AUTO_START": "1",
        }
        with mock.patch.dict(os.environ, env, clear=False):
            cfg = webui.seed_defaults_from_env()
        self.assertEqual(cfg["IFACE"], "eth9")
        self.assertEqual(cfg["TARGET_IP"], "192.0.2.10")
        self.assertEqual(cfg["FIRMWARE"], "12.00")
        self.assertEqual(cfg["PS5_MAC"], "02:00:5e:00:53:01")
        self.assertEqual(cfg["RETRY_DELAY"], "4")
        self.assertEqual(cfg["AUTO_START"], "1")

    def test_auto_start_from_configured_env(self):
        with mock.patch.dict(os.environ, {"IFACE": "eth0"}, clear=False):
            os.environ.pop("WEBUI_AUTO_START", None)
            os.environ.pop("AUTO_START", None)
            self.assertTrue(webui.default_auto_start())
        with mock.patch.dict(os.environ, {"WEBUI_AUTO_START": "0", "IFACE": "eth0"}, clear=False):
            self.assertFalse(webui.default_auto_start())

    def test_save_and_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = webui.normalize_config({
                "IFACE": first_iface(),
                "TARGET_IP": "192.0.2.55",
                "FIRMWARE": "13.00",
                "AUTO_START": "1",
                "PS5_MAC": "00:e4:21:18:ac:df",
            })
            path = webui.save_config(cfg, tmp)
            self.assertTrue(path.is_file())
            loaded = webui.load_config(tmp)
            self.assertEqual(loaded["TARGET_IP"], "192.0.2.55")
            self.assertEqual(loaded["AUTO_START"], "1")
            self.assertEqual(loaded["PS5_MAC"], "00:e4:21:18:ac:df")

    def test_saved_config_overrides_env_seed(self):
        with tempfile.TemporaryDirectory() as tmp:
            webui.save_config({"TARGET_IP": "192.0.2.77", "IFACE": first_iface()}, tmp)
            with mock.patch.dict(os.environ, {"TARGET_IP": "192.0.2.10"}, clear=False):
                loaded = webui.load_config(tmp)
            self.assertEqual(loaded["TARGET_IP"], "192.0.2.77")

    def test_firmware_list_comes_from_blu_autoload(self):
        full, extra = blu_autoload.firmware_versions()
        choices = webui.firmware_choices()
        self.assertEqual(choices["full"], full)
        self.assertEqual(choices["scenet_only"], extra)
        self.assertIn("13.00", choices["full"])
        self.assertGreaterEqual(len(choices["full"]), 56)

    def test_interface_detection_skips_loopback_and_prefers_lan(self):
        names = webui.list_interfaces()
        self.assertNotIn("lo", names)
        ranked = webui.preferred_interface(["docker0", "wlan0", "eth0"])
        self.assertEqual(ranked, "eth0")
        ranked = webui.preferred_interface(["docker0", "end0", "br-abc"])
        self.assertEqual(ranked, "end0")

    def test_mac_preview_uses_blu_autoload_helper(self):
        mac = "02:00:5e:00:53:01"
        self.assertEqual(webui.derive_link_local(mac), blu_autoload.mac_to_link_local(mac))


class ValidationTests(unittest.TestCase):
    def valid(self, **overrides):
        cfg = webui.normalize_config({
            "IFACE": first_iface(),
            "TARGET_IP": "192.0.2.10",
            "FIRMWARE": "13.00",
            "PAYLOAD": "relapse",
            "RETRY_DELAY": "2",
            "KASLR_SETTLE_US": "0",
            "PAYLOAD_DELAY": "0",
            "ELFLDR_PORT": "9021",
            "AUTO_START": "0",
        })
        cfg.update({k: str(v) for k, v in overrides.items()})
        return cfg

    def test_accepts_valid_config(self):
        self.assertEqual(webui.validate_config(self.valid(), require_iface_exists=True), [])

    def test_rejects_bad_values(self):
        errors = webui.validate_config(self.valid(TARGET_IP="nope"), require_iface_exists=False)
        self.assertTrue(any("TARGET_IP" in e for e in errors))
        errors = webui.validate_config(self.valid(FIRMWARE="99.00"), require_iface_exists=False)
        self.assertTrue(any("firmware" in e for e in errors))
        errors = webui.validate_config(self.valid(PS5_MAC="bad"), require_iface_exists=False)
        self.assertTrue(any("PS5_MAC" in e for e in errors))
        errors = webui.validate_config(self.valid(PS5_LL="2001:db8::1"), require_iface_exists=False)
        self.assertTrue(any("link-local" in e for e in errors))
        errors = webui.validate_config(self.valid(RETRY_DELAY="-1"), require_iface_exists=False)
        self.assertTrue(any("RETRY_DELAY" in e for e in errors))
        errors = webui.validate_config(self.valid(ELFLDR_PORT="70000"), require_iface_exists=False)
        self.assertTrue(any("ELFLDR_PORT" in e for e in errors))
        errors = webui.validate_config(self.valid(PAYLOAD="other"), require_iface_exists=False)
        self.assertTrue(any("payload" in e for e in errors))

    def test_missing_interface_is_reported_when_required(self):
        errors = webui.validate_config(self.valid(IFACE="definitely-missing-iface"),
                                       require_iface_exists=True)
        self.assertTrue(any("does not exist" in e for e in errors))
        self.assertEqual(
            webui.validate_config(self.valid(IFACE="definitely-missing-iface"),
                                  require_iface_exists=False),
            [],
        )


class HttpApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fake = Path(self.tmp.name) / "fake_autoload.py"
        self.fake.write_text(FAKE_AUTOLOAD, encoding="utf-8")
        self.app = webui.WebUIApp(
            data_dir=self.tmp.name,
            app_dir=ROOT,
            autoload_script=self.fake,
            host="127.0.0.1",
            port=0,
        )
        self.app.config.update({
            "IFACE": first_iface(),
            "TARGET_IP": "192.0.2.10",
            "FIRMWARE": "13.00",
            "AUTO_START": "0",
        })
        self.app.supervisor.set_config(self.app.config)
        self.httpd = self.app.start_background()
        self.port = self.httpd.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        self.app.stop_background()
        self.tmp.cleanup()

    def test_index_and_static_assets(self):
        with urllib.request.urlopen(self.base + "/", timeout=5) as resp:
            html = resp.read().decode("utf-8")
        self.assertIn("PS5 blu-point autoloader", html)
        self.assertIn("no login", html)
        self.assertIn("rel=\"icon\"", html)
        with urllib.request.urlopen(self.base + "/style.css", timeout=5) as resp:
            self.assertIn("--bg", resp.read().decode("utf-8"))
        with urllib.request.urlopen(self.base + "/app.js", timeout=5) as resp:
            self.assertIn("EventSource", resp.read().decode("utf-8"))

    def test_status_and_config_endpoints(self):
        code, status = http_json(self.base + "/api/status")
        self.assertEqual(code, 200)
        self.assertIn(status["state"], {"stopped", "running", "starting"})
        code, meta = http_json(self.base + "/api/config")
        self.assertEqual(code, 200)
        self.assertEqual(meta["config"]["TARGET_IP"], "192.0.2.10")
        self.assertIn("13.00", meta["firmware"])
        self.assertNotIn("lo", meta["interfaces"])
        self.assertFalse(meta["webui"]["auth"])

    def test_save_config_and_mac_preview(self):
        payload = {
            "IFACE": first_iface(),
            "TARGET_IP": "192.0.2.20",
            "FIRMWARE": "13.00",
            "PS5_MAC": "02:00:5e:00:53:01",
            "AUTO_START": "1",
        }
        code, data = http_json(self.base + "/api/config", method="POST", payload=payload)
        self.assertEqual(code, 200)
        self.assertEqual(data["config"]["TARGET_IP"], "192.0.2.20")
        saved = json.loads((Path(self.tmp.name) / "webui-config.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["TARGET_IP"], "192.0.2.20")
        code, preview = http_json(self.base + "/api/mac-preview?mac=02:00:5e:00:53:01")
        self.assertEqual(code, 200)
        self.assertEqual(preview["ps5_ll"], "fe80::5eff:fe00:5301")

    def test_save_rejects_invalid_config(self):
        code, data = http_json(
            self.base + "/api/config",
            method="POST",
            payload={"TARGET_IP": "bad", "IFACE": first_iface(), "FIRMWARE": "13.00"},
        )
        self.assertEqual(code, 400)
        self.assertTrue(data["errors"])

    def test_dry_run_endpoint(self):
        code, data = http_json(
            self.base + "/api/dry-run",
            method="POST",
            payload={"config": {"IFACE": first_iface(), "TARGET_IP": "192.0.2.10", "FIRMWARE": "13.00"}},
        )
        self.assertEqual(code, 200)
        self.assertTrue(data["ok"])
        self.assertIn("dry-run-ok", data["output"])

    def test_real_blu_autoload_dry_run(self):
        supervisor = webui.Supervisor(webui.RingLog(), app_dir=ROOT, autoload_script=ROOT / "blu_autoload.py")
        result = supervisor.dry_run({
            "IFACE": first_iface(),
            "TARGET_IP": "192.0.2.10",
            "FIRMWARE": "13.00",
            "PAYLOAD": "relapse",
            "RETRY_DELAY": "2",
            "KASLR_SETTLE_US": "0",
            "PAYLOAD_DELAY": "0",
            "ELFLDR_PORT": "9021",
        })
        self.assertTrue(result["ok"], result)
        self.assertIn("Target:", result["output"])

    def test_start_stop_and_config_error(self):
        code, data = http_json(self.base + "/api/start", method="POST", payload={})
        self.assertEqual(code, 200)
        deadline = time.time() + 3
        running = False
        while time.time() < deadline:
            _, status = http_json(self.base + "/api/status")
            if status.get("running"):
                running = True
                break
            time.sleep(0.05)
        self.assertTrue(running)
        code, data = http_json(self.base + "/api/stop", method="POST", payload={})
        self.assertEqual(code, 200)
        self.assertFalse(data["status"]["running"])

        with mock.patch.dict(os.environ, {"FAKE_EXIT": "2"}):
            code, data = http_json(self.base + "/api/start", method="POST", payload={})
            self.assertEqual(code, 200)
            deadline = time.time() + 3
            state = None
            while time.time() < deadline:
                _, status = http_json(self.base + "/api/status")
                state = status["state"]
                if state == "config_error":
                    break
                time.sleep(0.05)
            self.assertEqual(state, "config_error")
            self.assertEqual(status["last_exit_code"], 2)
            self.assertFalse(status["running"])

    def test_logs_snapshot_clear_and_sse(self):
        self.app.logs.append("hello-sse-line", source="test")
        code, data = http_json(self.base + "/api/logs")
        self.assertEqual(code, 200)
        self.assertTrue(any(item["line"] == "hello-sse-line" for item in data["logs"]))

        req = urllib.request.Request(self.base + "/api/logs/stream")
        with urllib.request.urlopen(req, timeout=5) as resp:
            self.assertIn("text/event-stream", resp.headers.get("Content-Type", ""))
            buf = b""
            deadline = time.time() + 4
            while time.time() < deadline and b"hello-sse-line" not in buf:
                chunk = resp.read(256)
                if not chunk:
                    break
                buf += chunk
                if b"\n\n" in buf and b"hello-sse-line" in buf:
                    break
        self.assertIn(b"hello-sse-line", buf)

        code, data = http_json(self.base + "/api/logs/clear", method="POST", payload={})
        self.assertEqual(code, 200)
        _, logs = http_json(self.base + "/api/logs")
        self.assertEqual(logs["logs"], [])

    def test_diagnostics_endpoint_returns_anonymized_report(self):
        self.app.config["TARGET_IP"] = "192.0.2.10"
        self.app.logs.append("probe 192.0.2.10 mac 02:00:5e:00:53:01", source="test")
        code, data = http_json(self.base + "/api/diagnostics", method="POST", payload={}, timeout=45)
        self.assertEqual(code, 200)
        self.assertTrue(data["ok"])
        self.assertTrue(data["anonymized"])
        report = data["report"]
        self.assertIn("diagnostic report", report.lower())
        self.assertNotIn("192.0.2.10", report)
        self.assertNotIn("02:00:5e:00:53:01", report)

    def test_firmware_and_interfaces_endpoints(self):
        code, fw = http_json(self.base + "/api/firmware")
        self.assertEqual(code, 200)
        self.assertEqual(fw["full"], blu_autoload.firmware_versions()[0])
        code, ifs = http_json(self.base + "/api/interfaces")
        self.assertEqual(code, 200)
        self.assertIsInstance(ifs["interfaces"], list)


class RingLogTests(unittest.TestCase):
    def test_ring_buffer_is_bounded(self):
        logs = webui.RingLog(maxlen=3)
        for i in range(5):
            logs.append(f"line-{i}")
        snap = logs.snapshot()
        self.assertEqual([item["line"] for item in snap], ["line-2", "line-3", "line-4"])


if __name__ == "__main__":
    unittest.main()
