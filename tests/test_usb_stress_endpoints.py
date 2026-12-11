# Licensed under the Apache-2.0 license

from contextlib import nullcontext
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from usb_stress_endpoints import EndpointProfile, filter_profiles, profiles, sweep
from usb_stress import StressError
from usb_stress import Capabilities, PyUsbTransport
from types import SimpleNamespace


class EndpointSweepTests(unittest.TestCase):
    def test_pairing_and_traffic_filters_preserve_order_and_cover_all_combinations(self):
        selected = [
            EndpointProfile(1, 1, 2, 2, 1),
            EndpointProfile(2, 2, 2, 2, 30),
            EndpointProfile(3, 4, 2, 2, 6),
            EndpointProfile(3, 4, 2, 3, 7),
            EndpointProfile(3, 4, 3, 2, 8),
            EndpointProfile(3, 4, 3, 3, 9),
        ]
        self.assertEqual(filter_profiles(selected, True, "same", "bulk"),
                         [(1, selected[1])])
        self.assertEqual(filter_profiles(selected, False, "different", "bulk"),
                         [(2, selected[2])])
        self.assertEqual(filter_profiles(selected, False, "any", "interrupt"),
                         [(5, selected[5])])
        self.assertEqual(filter_profiles(selected, False, "different", "mixed"),
                         [(3, selected[3]), (4, selected[4])])
        self.assertEqual(filter_profiles(selected, False, "same", "interrupt"), [])
        self.assertEqual(filter_profiles(selected, False, "any", "all"),
                         list(enumerate(selected)))
        with self.assertRaises(ValueError):
            filter_profiles(selected, False, "invalid", "bulk")
        with self.assertRaises(ValueError):
            filter_profiles(selected, False, "any", "iso")

    def test_fixed_direction_profiles_never_reverse_endpoint_direction(self):
        selected = profiles(14, 14, 19, fixed_directions=True)
        self.assertEqual(len(selected), 28)
        self.assertEqual({p.out_endpoint for p in selected}, set(range(1, 14, 2)))
        self.assertEqual({p.in_endpoint for p in selected}, set(range(2, 15, 2)))
        self.assertTrue(all(p.in_endpoint == p.out_endpoint + 1 for p in selected))
        for p in selected:
            kind = (int(p.out_type == 3) << 1) | int(p.in_type == 3)
            self.assertEqual(p.alternate, 2 + ((p.out_endpoint - 1) // 2) * 4 + kind)
        self.assertEqual(selected, profiles(14, 14, 19, fixed_directions=True))
        self.assertEqual(len(profiles(7, 7, 19, fixed_directions=True)), 12)
        extended = profiles(14, 14, 19, fixed_directions=True, same_ep2=True)
        self.assertEqual(len(extended), 29)
        self.assertEqual([p for p in extended if p.out_endpoint == p.in_endpoint],
                         [EndpointProfile(2, 2, 2, 2, 30)])

    def test_full_same_endpoint_mapping_and_filters_cover_all_advertised_combinations(self):
        for out_max, in_max in ((14, 14), (7, 7), (8, 7), (1, 1)):
            selected = profiles(out_max, in_max, 19, fixed_directions=True, same_endpoints=True)
            self.assertEqual(selected, profiles(out_max, in_max, 19, fixed_directions=True,
                                                same_endpoints=True))
            different = profiles(out_max, in_max, 19, fixed_directions=True)
            self.assertEqual({p.alternate: p for p in selected if p.out_endpoint != p.in_endpoint},
                             {p.alternate: p for p in different})
            same = [p for p in selected if p.out_endpoint == p.in_endpoint]
            self.assertEqual({(p.out_endpoint, p.out_type, p.in_type) for p in same},
                             {(ep, out_type, in_type)
                              for ep in range(1, min(out_max, in_max) + 1)
                              for out_type in (2, 3) for in_type in (2, 3)})
            self.assertEqual(sorted(p.alternate for p in selected),
                             list(range(2, len(selected) + 2)))
            if min(out_max, in_max) >= 2:
                self.assertIn(EndpointProfile(2, 2, 2, 2, len(different) + 2), same)
            for traffic, multiplier in (("bulk", 1), ("interrupt", 1), ("mixed", 2), ("all", 4)):
                self.assertEqual(len(filter_profiles(selected, False, "same", traffic)),
                                 min(out_max, in_max) * multiplier)
                self.assertEqual(len(filter_profiles(selected, True, "same", traffic)),
                                 (min(out_max, in_max) - 1) * multiplier)
        with self.assertRaises(ValueError):
            profiles(14, 14, 19, same_endpoints=True)
        with self.assertRaises(ValueError):
            profiles(14, 14, 19, fixed_directions=True, same_ep2=True, same_endpoints=True)

    def test_capabilities_accept_new_alternates_only_with_sweep_capability(self):
        def raw(alternate, features):
            return struct.pack("<4sBBBBHHI", b"CST1", 1, 1, alternate, 2, 512, 1024, features)
        self.assertEqual(Capabilities.decode(raw(85, 0x1f)).alternate, 85)
        self.assertEqual(Capabilities.decode(raw(86, 0x3f)).alternate, 86)
        for alternate, features in ((86, 0x1f), (85, 0x0f), (87, 0x3f)):
            with self.assertRaises(StressError):
                Capabilities.decode(raw(alternate, features))

    def test_selects_advertised_static_alternate_without_reset_or_descriptor_change(self):
        profile = EndpointProfile(3, 4, 3, 2, 12)
        endpoints = [
            SimpleNamespace(bEndpointAddress=3, bmAttributes=3, wMaxPacketSize=512),
            SimpleNamespace(bEndpointAddress=0x84, bmAttributes=2, wMaxPacketSize=512),
        ]
        transport = object.__new__(PyUsbTransport)
        transport.device = SimpleNamespace(get_active_configuration=lambda: {(0, 12): endpoints})
        transport.settings = SimpleNamespace(interface=0)
        selected = []
        transport.set_alternate = selected.append
        transport.control_read = lambda request, length: bytes([2, 7, 7, 3, 4, 3, 2, 12])
        self.assertEqual(transport.select_endpoint_profile(profile), 512)
        self.assertEqual(selected, [12])
        with self.assertRaisesRegex(StressError, "not advertised"):
            transport.select_endpoint_profile(EndpointProfile(1, 1, 2, 2))

    def test_seeded_profiles_cover_each_direction_and_traffic_combination(self):
        selected = profiles(7, 7, 19)
        self.assertEqual(selected, profiles(7, 7, 19))
        self.assertNotEqual(selected, profiles(7, 7, 20))
        for kind in (2, 3):
            self.assertEqual({p.out_endpoint for p in selected if p.out_type == kind},
                             set(range(1, 8)))
            self.assertEqual({p.in_endpoint for p in selected if p.in_type == kind},
                             set(range(1, 8)))
        self.assertEqual({(p.out_type, p.in_type) for p in selected},
                         {(2, 2), (2, 3), (3, 2), (3, 3)})
        with self.assertRaises(ValueError):
            profiles(0, 7, 19)

    def test_payload_corruption_fails_and_restores_legacy_profile(self):
        class Fake:
            selected = []
            def control_read(self, request, length):
                return bytes([2, 1, 1, 1, 1, 2, 2, 0])
            def select_endpoint_profile(self, profile):
                self.selected.append(profile)
                return 64
            def set_alternate(self, alternate):
                pass
            def control_write(self, request, value):
                pass
            def endpoint_write(self, endpoint, data):
                self.data = data
                return len(data)
            def endpoint_read(self, endpoint, length):
                return self.data + b"corrupt"

        fake = Fake()
        with self.assertRaisesRegex(StressError, "payload mismatch"):
            sweep(fake, 1, 3, lambda _: nullcontext())
        self.assertEqual(fake.selected[-1], EndpointProfile(1, 1, 2, 2))
        with self.assertRaisesRegex(StressError, "leave no advertised endpoint profiles"):
            sweep(fake, 1, 3, lambda _: nullcontext(), skip_ep1=True)

    def test_sweep_uses_selected_endpoints_and_validates_recovery(self):
        class Fake:
            def __init__(self):
                self.data = b""
                self.halts = set()
                self.current = EndpointProfile(1, 1, 2, 2)
            def control_read(self, request, length):
                return bytes([2, 3, 3, 1, 1, 2, 2, 0])
            def select_endpoint_profile(self, profile):
                self.current = profile
                return 64
            def set_alternate(self, alternate):
                pass
            def control_write(self, request, value):
                pass
            def endpoint_write(self, endpoint, data):
                if endpoint != self.current.out_endpoint:
                    raise AssertionError("Wrong OUT endpoint")
                self.data = data
                return len(data)
            def endpoint_read(self, endpoint, length):
                if endpoint != self.current.in_endpoint | 0x80:
                    raise AssertionError("Wrong IN endpoint")
                return self.data
            def halt(self, endpoint):
                self.halts.add(endpoint)
            def clear_halt(self, endpoint):
                self.halts.remove(endpoint)
            def halted(self, endpoint):
                return endpoint in self.halts
        fake = Fake()
        result = sweep(fake, 1, 3, lambda _: nullcontext())
        self.assertEqual(len(result["profiles"]), 12)
        self.assertEqual(fake.current, EndpointProfile(1, 1, 2, 2))
        filtered = sweep(fake, 1, 3, lambda _: nullcontext(), skip_ep1=True)
        expected = [p for p in result["profiles"] if p["out"] != 1 and p["incoming"] != 1]
        self.assertEqual(filtered["profiles"], expected)
        self.assertEqual(filtered["skipped_profiles"], 8)
        fake.control_read = lambda request, length: bytes([3, 6, 6, 1, 1, 2, 2, 0])
        fixed = sweep(fake, 1, 3, lambda _: nullcontext(), skip_ep1=True)
        self.assertEqual(fixed["mapping_version"], 3)
        self.assertEqual(len(fixed["profiles"]), 8)
        self.assertEqual({p["out"] for p in fixed["profiles"]}, {3, 5})
        self.assertEqual({p["incoming"] for p in fixed["profiles"]}, {4, 6})
        fake.control_read = lambda request, length: bytes([4, 14, 14, 1, 1, 2, 2, 0])
        same = sweep(fake, 1, 3, lambda _: nullcontext(), pairing="same", traffic="bulk")
        self.assertEqual({(p["out"], p["incoming"]) for p in same["profiles"]},
                         {(1, 1), (2, 2)})
        no_ep1 = sweep(fake, 1, 3, lambda _: nullcontext(), skip_ep1=True,
                       pairing="same", traffic="bulk")
        self.assertEqual([(p["out"], p["incoming"]) for p in no_ep1["profiles"]], [(2, 2)])
        with self.assertRaisesRegex(StressError, "no advertised endpoint profiles"):
            sweep(fake, 1, 3, lambda _: nullcontext(), pairing="same", traffic="interrupt")
        fake.control_read = lambda request, length: bytes([5, 14, 14, 1, 1, 2, 2, 0])
        for pairing, count in (("same", 14), ("different", 7), ("any", 21)):
            for traffic, multiplier in (("bulk", 1), ("interrupt", 1), ("mixed", 2), ("all", 4)):
                with self.subTest(pairing=pairing, traffic=traffic):
                    result = sweep(fake, 1, 3, lambda _: nullcontext(),
                                   pairing=pairing, traffic=traffic)
                    self.assertEqual(result["mapping_version"], 5)
                    self.assertEqual(len(result["profiles"]), count * multiplier)
                    self.assertEqual(len({p["alternate"] for p in result["profiles"]}),
                                     count * multiplier)
                    self.assertEqual(fake.current, EndpointProfile(1, 1, 2, 2))


if __name__ == "__main__":
    unittest.main()
