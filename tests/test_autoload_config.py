import argparse
import unittest
from unittest import mock

import blu_autoload


def args(**overrides):
    base = dict(
        skip_exploit=False,
        target_ip="192.0.2.10",
        iface="eth0",
        firmware="13.00",
        payload="relapse",
        ps5_mac=None,
        ps5_ll=None,
        retry_delay=2.0,
        payload_delay=15.0,
    )
    base.update(overrides)
    return argparse.Namespace(**base)


class AutoloadConfigTests(unittest.TestCase):
    def test_mac_to_link_local(self):
        self.assertEqual(blu_autoload.mac_to_link_local("02:00:5e:00:53:01"),
                         "fe80::5eff:fe00:5301")
        self.assertEqual(blu_autoload.mac_to_link_local("00-1a-2b-3c-4d-5e"),
                         "fe80::21a:2bff:fe3c:4d5e")
        self.assertEqual(blu_autoload.mac_to_link_local("00:e4:21:18:ac:df"),
                         "fe80::2e4:21ff:fe18:acdf")
        self.assertIsNone(blu_autoload.mac_to_link_local("not-a-mac"))

    def test_validate_derives_link_local(self):
        a = args(ps5_mac="02:00:5e:00:53:01")
        with mock.patch("socket.if_nametoindex", return_value=1), \
             mock.patch.object(blu_autoload, "firmware_versions", return_value=(["13.00"], [])):
            self.assertIsNone(blu_autoload.validate_config(a))
        self.assertEqual(a.ps5_ll, "fe80::5eff:fe00:5301")

    def test_validate_rejects_bad_values(self):
        with mock.patch("socket.if_nametoindex", side_effect=OSError), \
             mock.patch.object(blu_autoload, "firmware_versions", return_value=(["13.00"], [])):
            self.assertIn("does not exist", blu_autoload.validate_config(args()))
        self.assertIn("invalid TARGET_IP", blu_autoload.validate_config(args(target_ip="bad")))
        with mock.patch("socket.if_nametoindex", return_value=1), \
             mock.patch.object(blu_autoload, "firmware_versions", return_value=(["13.00"], [])):
            self.assertIn("unknown firmware", blu_autoload.validate_config(args(firmware="99.00")))
            self.assertIn("invalid PS5_MAC", blu_autoload.validate_config(args(ps5_mac="bad")))
        with mock.patch("socket.if_nametoindex", return_value=1), \
             mock.patch.object(blu_autoload, "firmware_versions", return_value=(["13.00"], [])):
            self.assertIsNone(blu_autoload.validate_config(args(skip_exploit=True, iface="missing")))

    def test_env_helper_treats_empty_as_default(self):
        with mock.patch.dict("os.environ", {"X": ""}, clear=False):
            self.assertEqual(blu_autoload.env("X", "fallback"), "fallback")
        with mock.patch.dict("os.environ", {"X": "value"}, clear=False):
            self.assertEqual(blu_autoload.env("X", "fallback"), "value")


if __name__ == "__main__":
    unittest.main()
