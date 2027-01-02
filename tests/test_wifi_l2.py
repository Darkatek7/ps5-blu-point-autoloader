import ipaddress
import os
import unittest
from unittest import mock

import wifi_l2

PS5_MAC = "aa:bb:cc:dd:ee:ff"
HOST_MAC = "02:11:22:33:44:55"
ROUTER_MAC = "02:66:77:88:99:aa"
PS5_LL = "fe80::a8bb:ccff:fedd:eeff"
ROUTER_LL = "fe80::66:77ff:fe88:99aa"
HOST_LL = "fe80::11:22ff:fe33:4455"


def _icmp(frame):
    src = frame[14 + 8:14 + 24]
    dst = frame[14 + 24:14 + 40]
    return src, dst, frame[54:]


class WifiL2PacketTests(unittest.TestCase):
    def test_mac_to_link_local(self):
        self.assertEqual(wifi_l2.mac_to_link_local(PS5_MAC),
                         "fe80::a8bb:ccff:fedd:eeff")
        self.assertEqual(wifi_l2.mac_to_link_local("02:00:5e:00:53:01"),
                         "fe80::5eff:fe00:5301")
        self.assertIsNone(wifi_l2.mac_to_link_local("not-a-mac"))

    def test_checksum_pads_odd_payload(self):
        src = wifi_l2.socket.inet_pton(wifi_l2.socket.AF_INET6, HOST_LL)
        dst = wifi_l2.socket.inet_pton(wifi_l2.socket.AF_INET6, "ff02::1")
        payload = b"\x80\x00\x00"
        data = src + dst + (3).to_bytes(4, "big") + b"\x00\x00\x00\x3a"
        data += payload + b"\x00"
        total = sum((data[i] << 8) + data[i + 1] for i in range(0, len(data), 2))
        while total >> 16:
            total = (total & 0xFFFF) + (total >> 16)
        self.assertEqual(wifi_l2.checksum6(src, dst, payload), (~total) & 0xFFFF)

    def test_ra_frame(self):
        frame = wifi_l2.build_ra(HOST_MAC, src_ip=HOST_LL)
        self.assertEqual(frame[:6], b"\x33\x33\x00\x00\x00\x01")
        self.assertEqual(frame[6:12], wifi_l2.mac_bytes(HOST_MAC))
        self.assertEqual(frame[12:14], b"\x86\xdd")
        src, dst, icmp = _icmp(frame)
        self.assertEqual(str(ipaddress.IPv6Address(src)), HOST_LL)
        self.assertEqual(str(ipaddress.IPv6Address(dst)), "ff02::1")
        self.assertEqual(frame[20], 58)          # next header: ICMPv6
        self.assertEqual(frame[21], 255)         # hop limit
        self.assertEqual(icmp[0], 134)           # Router Advertisement
        self.assertEqual(icmp[4], 64)            # cur hop limit
        self.assertEqual(icmp[5], 0xC0)          # M=1, O=1
        self.assertEqual(frame[-8:-6], b"\x01\x01")     # SLLA option
        self.assertEqual(frame[-6:], wifi_l2.mac_bytes(HOST_MAC))
        self.assertEqual(wifi_l2.checksum6(src, dst, icmp), 0)
        self.assertEqual(frame[54 + 16 + 16:54 + 16 + 24][:8],
                         b"\x20\x01\x0d\x20\x00\x00\x00\x00")

    def test_na_frame_override(self):
        frame = wifi_l2.build_na(PS5_LL, ROUTER_LL, HOST_MAC, ROUTER_MAC,
                                 PS5_LL, HOST_MAC)
        self.assertEqual(frame[:6], wifi_l2.mac_bytes(ROUTER_MAC))
        self.assertEqual(frame[6:12], wifi_l2.mac_bytes(HOST_MAC))
        self.assertEqual(frame[12:14], b"\x86\xdd")
        src, dst, icmp = _icmp(frame)
        self.assertEqual(str(ipaddress.IPv6Address(src)), PS5_LL)
        self.assertEqual(str(ipaddress.IPv6Address(dst)), ROUTER_LL)
        self.assertEqual(frame[21], 255)
        self.assertEqual(icmp[0], 136)           # Neighbor Advertisement
        self.assertEqual(icmp[4:8], b"\x20\x00\x00\x00")  # Override flag
        self.assertEqual(icmp[8:24],
                         wifi_l2.socket.inet_pton(wifi_l2.socket.AF_INET6, PS5_LL))
        self.assertEqual(icmp[24:26], b"\x02\x01")       # TLLA option
        self.assertEqual(icmp[26:], wifi_l2.mac_bytes(HOST_MAC))
        self.assertEqual(wifi_l2.checksum6(src, dst, icmp), 0)

    def test_na_restore_carries_ps5_mac(self):
        frame = wifi_l2.build_na(PS5_LL, ROUTER_LL, PS5_MAC, ROUTER_MAC,
                                 PS5_LL, PS5_MAC)
        self.assertEqual(frame[6:12], wifi_l2.mac_bytes(PS5_MAC))
        self.assertEqual(frame[-6:], wifi_l2.mac_bytes(PS5_MAC))


class WifiL2ParseTests(unittest.TestCase):
    def test_parse_default_router_ll(self):
        text = ("default via fe80::66:77ff:fe88:99aa dev wlan0 proto ra "
                "metric 1024 expires 1799sec hoplimit 64 pref medium\n")
        self.assertEqual(wifi_l2.parse_default_router_ll(text), ROUTER_LL)
        self.assertIsNone(wifi_l2.parse_default_router_ll(""))

    def test_parse_neigh_mac(self):
        text = f"{ROUTER_LL} dev wlan0 lladdr 02:66:77:88:99:aa router REACHABLE\n"
        self.assertEqual(wifi_l2.parse_neigh_mac(text, ROUTER_LL), ROUTER_MAC)
        self.assertIsNone(wifi_l2.parse_neigh_mac(text, PS5_LL))
        self.assertIsNone(wifi_l2.parse_neigh_mac("", ROUTER_LL))


class WifiDockerTests(unittest.TestCase):
    def test_dockerfile_copies_wifi_l2(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "Dockerfile"), encoding="utf-8") as fh:
            dockerfile = fh.read()
        self.assertIn("wifi_l2.py", dockerfile)


class WifiWebuiConfigTests(unittest.TestCase):
    def test_webui_seeds_and_normalizes_wifi_keys(self):
        import webui

        with mock.patch.dict(os.environ, {"WIFI_WORKAROUND": "1", "ROUTER_LL": ROUTER_LL,
                                          "ROUTER_MAC": ROUTER_MAC}, clear=False):
            cfg = webui.seed_defaults_from_env()
        self.assertEqual(cfg["WIFI_WORKAROUND"], "1")
        self.assertEqual(cfg["ROUTER_LL"], ROUTER_LL)
        norm = webui.normalize_config(cfg)
        self.assertEqual(norm["WIFI_WORKAROUND"], "1")
        norm_off = webui.normalize_config({**cfg, "WIFI_WORKAROUND": "nope"})
        self.assertEqual(norm_off["WIFI_WORKAROUND"], "0")


if __name__ == "__main__":
    unittest.main()
