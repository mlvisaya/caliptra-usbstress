# Licensed under the Apache-2.0 license

import struct
import unittest
from itertools import count, cycle
from unittest.mock import patch

from test_usb_stress import Device
from usb_stress import StressError, Suite


class RegisterDevice(Device):
    def __init__(self):
        super().__init__()
        self.events = 0
        self.pending = 0
        self.clear_seen = self.mask = 0x3ffffffc
        self.supported = True
        self.fail_events = False
        self.interrupt = False

    def control_read(self, request, length):
        if request == 0x5d:
            data = bytearray(super().control_read(request, length))
            if self.supported:
                data[12] |= 0x40
            return bytes(data)
        if request == 0x63:
            return bytes([5, 14, 14, 1, 1, 2, 2, self.alternate])
        if request == 0x69:
            return struct.pack("<8I", 1, self.mask, self.pending, self.mask,
                               self.clear_seen, 0, 0, self.events)
        return super().control_read(request, length)

    def select_endpoint_profile(self, profile):
        self.interrupt = profile.out_type == 3
        self.set_alternate(profile.alternate)
        if self.interrupt and not self.fail_events:
            self.events += 2
        return self.packet

    def endpoint_write(self, endpoint, data):
        return self.bulk_write(data)

    def endpoint_read(self, endpoint, length):
        return self.bulk_read(length)

    def clear_halt(self, endpoint):
        super().clear_halt(endpoint)
        if self.interrupt and not self.fail_events:
            self.events += 1


class RegisterTests(unittest.TestCase):
    def test_frame_numbers_require_upper_bits_wrap_and_valid_protocol(self):
        for scenario in ("pass", "frozen", "low_bits_only", "no_wrap", "invalid", "short"):
            device = Device()
            read = device.control_read
            frames = iter(range(0, 2048, 32)) if scenario == "no_wrap" else cycle(
                (0, 31) if scenario == "low_bits_only" else (0, 0x7ff))
            def control(request, length):
                if request == 0x5d:
                    raw = bytearray(read(request, length))
                    raw[12] |= 0x80
                    return bytes(raw)
                if request == 0x6a:
                    if scenario == "short":
                        return b""
                    frame = 0 if scenario == "frozen" else next(frames)
                    return struct.pack("<II", 2 if scenario == "invalid" else 1, frame)
                return read(request, length)
            device.control_read = control
            ticks = count()
            with self.subTest(scenario=scenario), patch(
                    "usb_stress.time.monotonic", side_effect=lambda: next(ticks) / 5), patch(
                    "usb_stress.time.sleep"):
                suite = Suite(device, 1, [1], 29, 0.01)
                if scenario == "pass":
                    result = suite.frame_numbers()
                    self.assertGreater(result["wraps"], 0)
                    self.assertEqual(result["required_mask"], "0x7e0")
                else:
                    with self.assertRaises(StressError):
                        suite.frame_numbers()

    def test_interrupt_self_test_checks_registers_nak_events_and_restores_bulk(self):
        device = RegisterDevice()
        result = Suite(device, 1, [1], 29, 1).interrupt_registers()
        self.assertEqual(result["nak_reset_events"], 4)
        self.assertEqual(result["tested_mask"], "0x3ffffffc")
        self.assertFalse(device.interrupt)
        self.assertEqual(device.alternate, 1)

    def test_interrupt_self_test_rejects_failures_and_restores_bulk(self):
        for field, value in (("pending", 4), ("clear_seen", 0), ("mask", 4),
                             ("fail_events", True), ("corrupt", True)):
            device = RegisterDevice()
            setattr(device, field, value)
            with self.subTest(field=field), self.assertRaises(StressError):
                Suite(device, 1, [1], 29, 1).interrupt_registers()
            self.assertFalse(device.interrupt)
            self.assertEqual(device.alternate, 1)

    def test_old_firmware_is_rejected_before_selecting_mode(self):
        device = RegisterDevice()
        device.supported = False
        with self.assertRaisesRegex(StressError, "lacks interrupt-register"):
            Suite(device, 1, [1], 29, 1).interrupt_registers()
        self.assertEqual(device.bulk_calls, 0)
        self.assertEqual(device.alternate, 0)
