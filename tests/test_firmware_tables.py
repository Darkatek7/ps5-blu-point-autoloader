import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ps5-blu-point"))

from offsets import SCENET, LC_GADGETS, LK_WRAPPERS, KERNEL  # noqa: E402
from chains.relapse import RELAPSE_OFFSETS  # noqa: E402


def version_key(v):
    return [int(x) for x in v.split(".")]


class FirmwareTablesTests(unittest.TestCase):
    def test_56_full_firmware_versions(self):
        full = sorted(set(KERNEL) & set(LC_GADGETS) & set(LK_WRAPPERS), key=version_key)
        self.assertEqual(len(full), 56)
        self.assertEqual(full[0], "2.00")
        self.assertEqual(full[-1], "13.60")

    def test_all_full_versions_have_relapse_and_scenet(self):
        full = set(KERNEL) & set(LC_GADGETS) & set(LK_WRAPPERS)
        self.assertEqual(full, set(SCENET) & full)
        self.assertTrue(full.issubset(RELAPSE_OFFSETS))

    def test_scenet_covers_14_00_only_extra(self):
        extras = set(SCENET) - set(KERNEL)
        self.assertEqual(extras, {"14.00"})

    def test_6x_relapse_node_mutex_matches_kernel_ntpadj(self):
        six = [fw for fw in KERNEL if fw.startswith("6.")]
        self.assertEqual(six, ["6.00", "6.02", "6.50"])
        for fw in six:
            self.assertEqual(RELAPSE_OFFSETS[fw]["node_mutex"], KERNEL[fw]["ntpadj"], fw)

    def test_all_full_versions_have_aio_submit_read_wrapper(self):
        full = sorted(set(KERNEL) & set(LC_GADGETS) & set(LK_WRAPPERS), key=version_key)
        missing = [fw for fw in full if "aio_submit_read" not in LK_WRAPPERS[fw]]
        self.assertEqual(missing, [])

    def test_5_50_relapse_oid_c_offsets(self):
        # 5.50 has its own OID C addresses (the 5.00/5.10 values made the
        # first kernel window switch after allproc lookup hang, issue #20).
        oid_c = RELAPSE_OFFSETS["5.50"]["oid_c"]
        self.assertEqual(oid_c["kind"], 0x02A5F0AC)
        self.assertEqual(oid_c["arg1"], 0x02A5F0B0)
        self.assertEqual(RELAPSE_OFFSETS["5.50"]["walk_counter"], 0x07413278)


if __name__ == "__main__":
    unittest.main()
