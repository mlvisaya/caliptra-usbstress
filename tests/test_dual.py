# Licensed under the Apache-2.0 license
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch

import usb_stress
from usb_stress_config import Settings, DUAL_TESTS
import usb_stress_dual as dual


class DualTests(unittest.TestCase):
    def test_config(self):
        s = Settings.cst1(vendor_id=0x424, product_id=7, tests=list(DUAL_TESTS))
        s.validate()
        s.tests.append("bulk")
        with self.assertRaises(ValueError):
            s.validate()

    def test_overlap(self):
        barrier = threading.Barrier(2)

        def work():
            barrier.wait(timeout=2)
            return {"ok": True}

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(dual.run_pair(pool, [work, work])["status"], "PASS")

    def test_report_and_routing(self):
        s = Settings.cst1(vendor_id=0x424, product_id=7,
                          tests=["dual_queued_bulk", "dual_queued_control"])

        @dataclass
        class Caps:
            packet_size: int = 512
        suite = MagicMock()
        suite.caps = Caps()
        with (tempfile.TemporaryDirectory() as directory,
              patch.object(dual.PyUsbTransport, "open") as opened,
              patch.object(dual, "Suite", return_value=suite),
              patch.object(dual, "execute", side_effect=[{"status": "FAIL"}, {"status": "PASS"}])):
            path = Path(directory) / "report.json"
            self.assertEqual(usb_stress.run(s, path), 1)
            report = json.loads(path.read_text())
            self.assertEqual(report["schema_version"], 1)
            self.assertEqual([c["status"] for c in report["tests"]], ["FAIL", "PASS"])
            self.assertEqual([c.args[1] for c in opened.call_args_list], [7, 8, 7, 8])
            self.assertEqual(opened.return_value.close.call_count, 4)
