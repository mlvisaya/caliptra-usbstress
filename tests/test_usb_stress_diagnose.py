# Licensed under the Apache-2.0 license

from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from usb_stress import StressError
from usb_stress_diagnose import compare_alternates, diagnose, read_trace
from usb_stress_endpoints import EndpointProfile


class DiagnosticTests(unittest.TestCase):
    def test_alternate_comparison_changes_only_switches_within_each_phase(self):
        class Fake:
            def __init__(self):
                self.commands = []
                self.switches = []
            def set_alternate(self, alternate):
                self.switches.append(alternate)
            def control_write(self, request, value):
                self.commands.append((request, value))
            def clear_halt(self, endpoint):
                pass
            def endpoint_write(self, endpoint, payload):
                if payload != b"test" or endpoint != 1:
                    raise AssertionError("Different payload/endpoint")
                return 4
            def endpoint_read(self, endpoint, length):
                return b"test"
        transport = Fake()
        cases = []
        compare_alternates(transport, 2, cases)
        self.assertEqual(len(cases), 12)
        self.assertEqual(transport.commands, [(0x5e, 1)] * 3)
        self.assertEqual(transport.switches, [0, 1] * 5)
        self.assertTrue(all(case["status"] == "PASS" for case in cases))

    def test_ep1_baseline_uses_no_sweep_or_trace_extension(self):
        class Fake:
            def __init__(self):
                self.data = b""
            def set_alternate(self, alternate):
                if alternate not in (0, 1):
                    raise AssertionError("Nonlegacy alternate")
            def control_write(self, request, value):
                if request != 0x5e or value != 1:
                    raise AssertionError("Nonlegacy control")
            def endpoint_write(self, endpoint, data):
                if endpoint != 1:
                    raise AssertionError("Wrong baseline endpoint")
                self.data = data
                return len(data)
            def endpoint_read(self, endpoint, length):
                if endpoint != 0x81:
                    raise AssertionError("Wrong baseline endpoint")
                return self.data
        cases = []
        diagnose(Fake(), 2, False, cases, ep1_only=True)
        self.assertEqual(len(cases), 4)
        self.assertTrue(all(case["status"] == "PASS" for case in cases))

    def test_trace_decodes_words_without_changing_byte_order(self):
        class Fake:
            def control_read(self, request, length):
                return bytes([1, 1, 32, 16, 0, 0, 0, 0])
            def standard_read(self, kind, request, index, unused, length):
                row = [0] * 16
                row[1] = 4
                row[10] = int.from_bytes(b"test", "little")
                return struct.pack("<16I", *row)
        row = read_trace(Fake())[0]
        self.assertEqual(row["event_name"], "out_complete_before_copy")
        self.assertEqual(row["out_first8"], b"test".hex() + "00000000")

    def test_records_failure_without_replaying_packet_and_restores_default(self):
        class Fake:
            def __init__(self):
                self.selected = None
                self.writes = 0
            def set_alternate(self, alternate):
                pass
            def control_write(self, request, value):
                pass
            def select_endpoint_profile(self, profile):
                self.selected = profile
                return 512
            def endpoint_write(self, endpoint, data):
                self.writes += 1
                raise StressError("injected OUT failure")
        transport = Fake()
        cases = []
        diagnose(transport, 1, False, cases)
        self.assertEqual(transport.writes, 3)
        self.assertEqual(len(cases), 3)
        self.assertTrue(all(case["status"] == "FAIL" for case in cases))
        self.assertEqual(transport.selected, EndpointProfile(1, 1, 2, 2))


if __name__ == "__main__":
    unittest.main()
