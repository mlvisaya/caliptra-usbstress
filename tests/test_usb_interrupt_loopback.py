# Licensed under the Apache-2.0 license

from types import SimpleNamespace
import unittest

from usb_interrupt_loopback import loopback


class Interface(list):
    bInterfaceNumber = 0
    bAlternateSetting = 0


class Configuration(list):
    bConfigurationValue = 1


class Device:
    def __init__(self):
        self.configuration = Configuration([Interface([
            SimpleNamespace(bEndpointAddress=address, bmAttributes=3,
                            bInterval=4, wMaxPacketSize=512)
            for address in (0x01, 0x81)
        ])])
        self.calls = []

    def __getitem__(self, index):
        return self.configuration

    def set_configuration(self, value):
        self.calls.append(("configuration", value))

    def write(self, endpoint, data, timeout):
        self.calls.append(("write", endpoint, data, timeout))
        return len(data)

    def read(self, endpoint, length, timeout):
        self.calls.append(("read", endpoint, length, timeout))
        return b"\x20"


class InterruptLoopbackTests(unittest.TestCase):
    def test_one_byte_echo_without_alternate_selection(self):
        device = Device()
        loopback(device, b"\x20", 5000)
        self.assertEqual(device.calls, [
            ("configuration", 1), ("write", 1, b"\x20", 5000),
            ("read", 0x81, 512, 5000),
        ])

    def test_rejects_sweep_and_bulk_firmware_before_writing(self):
        for sweep in (False, True):
            device = Device()
            if sweep:
                device.configuration.append(Interface())
            else:
                device.configuration[0][0].bmAttributes = 2
            with self.assertRaises(ValueError):
                loopback(device, b"\x20", 5000)
            self.assertEqual(device.calls, [])

    def test_mismatch_and_failed_out_do_not_retry(self):
        device = Device()
        with self.assertRaisesRegex(ValueError, "mismatch"):
            loopback(device, b"\x21", 5000)
        device = Device()
        device.write = lambda *args, **kwargs: 0
        with self.assertRaisesRegex(ValueError, "Short OUT"):
            loopback(device, b"\x20", 5000)
        self.assertEqual(device.calls, [("configuration", 1)])
