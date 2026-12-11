# Licensed under the Apache-2.0 license

import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import usb1
from usb_stress import PyUsbTransport, StressError, Suite
from usb_stress_advanced import AdvancedError, AsyncDevice
from usb_stress_config import Settings


class Transfer:
    def __init__(self, handle):
        self.handle = handle
        self.submitted = False
        self.closed = False

    def setIsochronous(self, endpoint, payload, callback, timeout, iso_transfer_length_list):
        self.endpoint, self.payload, self.callback = endpoint, payload, callback
        if iso_transfer_length_list != [512]:
            raise AssertionError("Expected one 512-byte packet")

    def submit(self):
        self.submitted = True

    def complete(self):
        self.submitted = False
        if self.endpoint == 1:
            self.handle.echo = self.payload
        self.callback(self)

    def getStatus(self):
        return self.handle.aggregate_status

    def iterISO(self):
        data = self.payload if self.endpoint == 1 else self.handle.echo
        return iter([(self.handle.packet_status, data[:self.handle.actual_length])])

    def isSubmitted(self):
        return self.submitted

    def close(self):
        self.closed = True


class Handle:
    def __init__(self):
        self.aggregate_status = usb1.TRANSFER_COMPLETED
        self.packet_status = usb1.TRANSFER_COMPLETED
        self.actual_length = 512
        self.echo = b""
        self.received_length = 512
        self.ready = True
        self.transfers = []
        self.alternates = []

    def getTransfer(self, iso_packets):
        if iso_packets != 1:
            raise AssertionError("Expected exactly one ISO packet")
        transfer = Transfer(self)
        self.transfers.append(transfer)
        return transfer

    def setInterfaceAltSetting(self, interface, alternate):
        self.alternates.append((interface, alternate))

    def controlRead(self, request_type, request, value, index, length, timeout):
        received = self.received_length if self.echo else 0
        return struct.pack("<BBHHBBII", 1, 86, 512, received,
                           int(bool(self.echo) and self.ready), 1, int(bool(self.echo)), 0)


def asynchronous(handle):
    device = object.__new__(AsyncDevice)
    device.handle = handle
    device.timeout_ms = 10
    device.settings = Settings.cst1(vendor_id=0x424, product_id=7)
    device._events = lambda: handle.transfers[-1].complete()
    return device


class IsoTests(unittest.TestCase):
    def test_native_handoff_accepts_inactive_alternate_and_selects_legacy_before_iso(self):
        device = object.__new__(AsyncDevice)
        handle = Mock()
        handle.getConfiguration.return_value = 1
        handle.controlRead.return_value = struct.pack("<4sBBBBHHI", b"CST1", 1, 0, 0, 2,
                                                     512, 1024, 0x3f)
        peer = Mock()
        peer.getVendorID.return_value = 0x424
        peer.getProductID.return_value = 7
        peer.open.return_value = handle
        device.context = Mock()
        device.context.getDeviceList.return_value = [peer]
        device.handle = None
        device.claimed = False
        device.vendor, device.product, device.timeout_ms = 0x424, 7, 5000
        device.settings = Settings.cst1(vendor_id=0x424, product_id=7)
        with device:
            handle.claimInterface.assert_called_once_with(0)
            handle.setInterfaceAltSetting.assert_called_once_with(0, 1)
        handle.releaseInterface.assert_called_once_with(0)
        handle.close.assert_called_once()

    def test_one_packet_echo_checks_status_and_restores_legacy_alternate(self):
        handle = Handle()
        payload = bytes(range(256)) * 2
        result = asynchronous(handle).iso_loopback(payload, 86)
        self.assertEqual([transfer.endpoint for transfer in handle.transfers], [1, 0x81])
        self.assertTrue(all(transfer.closed for transfer in handle.transfers))
        self.assertEqual(handle.alternates, [(0, 86), (0, 1)])
        self.assertEqual(result["firmware_received_bytes"], 512)
        self.assertEqual(result["incoming"]["actual_length"], 512)

    def test_aggregate_packet_errors_and_short_packets_fail_without_retry(self):
        for aggregate, packet, length in (
                (usb1.TRANSFER_TIMED_OUT, usb1.TRANSFER_COMPLETED, 512),
                (usb1.TRANSFER_COMPLETED, usb1.TRANSFER_ERROR, 512),
                (usb1.TRANSFER_COMPLETED, usb1.TRANSFER_COMPLETED, 511)):
            with self.subTest(aggregate=aggregate, packet=packet, length=length):
                handle = Handle()
                handle.aggregate_status, handle.packet_status = aggregate, packet
                handle.actual_length = length
                with self.assertRaises(AdvancedError):
                    asynchronous(handle).iso_loopback(bytes(512), 86)
                self.assertEqual(len(handle.transfers), 1)
                self.assertTrue(handle.transfers[0].closed)
                self.assertEqual(handle.alternates[-1], (0, 1))

    def test_missing_or_short_firmware_receipt_prevents_in_submission(self):
        for length, ready in ((511, True), (512, False)):
            handle = Handle()
            handle.received_length, handle.ready = length, ready
            with self.assertRaises(AdvancedError):
                asynchronous(handle).iso_loopback(bytes(512), 86)
            self.assertEqual([transfer.endpoint for transfer in handle.transfers], [1])
            self.assertEqual(handle.alternates[-1], (0, 1))

    def test_suite_rejects_old_firmware_before_any_iso_operation(self):
        transport = SimpleNamespace(
            control_read=lambda *_: struct.pack("<4sBBBBHHI", b"CST1", 1, 0, 1, 2, 512, 1024, 0x1f),
            iso_loopback=Mock(),
        )
        suite = Suite(transport, 1, [1], 19, 1)
        with self.assertRaisesRegex(StressError, "does not advertise"):
            suite.iso_loopback()
        transport.iso_loopback.assert_not_called()

    def test_cached_bulk_endpoint_is_rejected_before_async_claim(self):
        transport = object.__new__(PyUsbTransport)
        transport.settings = Settings.cst1(vendor_id=0x424, product_id=7)
        transport.control_read = lambda *_: struct.pack("<BBHHBBII", 1, 86, 512, 0, 0, 0, 0, 0)
        transport.close = Mock()
        endpoints = [
            SimpleNamespace(bEndpointAddress=address, bmAttributes=2,
                            wMaxPacketSize=512, bInterval=0)
            for address in (1, 0x81)
        ]
        transport.device = SimpleNamespace(get_active_configuration=lambda: {(0, 86): endpoints})
        with self.assertRaisesRegex(StressError, "ISO descriptors"):
            transport.iso_loopback(bytes(512))
        transport.close.assert_not_called()
