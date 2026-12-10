# Licensed under the Apache-2.0 license
"""One EP1 interrupt OUT byte followed by its IN echo, without SET_INTERFACE."""

import argparse
import sys
import time


def loopback(device, payload: bytes, timeout_ms: int) -> None:
    configuration = device[0]
    interfaces = list(configuration)
    if (configuration.bConfigurationValue != 1 or len(interfaces) != 1
            or interfaces[0].bInterfaceNumber != 0
            or interfaces[0].bAlternateSetting != 0):
        raise ValueError("Expected configuration 1, interface 0, alternate 0 only")
    endpoints = {endpoint.bEndpointAddress: endpoint for endpoint in interfaces[0]}
    if (set(endpoints) != {0x01, 0x81}
            or any(endpoint.bmAttributes & 3 != 3 for endpoint in endpoints.values())
            or any(endpoint.bInterval != 4 for endpoint in endpoints.values())
            or endpoints[0x01].wMaxPacketSize != endpoints[0x81].wMaxPacketSize
            or endpoints[0x01].wMaxPacketSize not in (64, 512)):
        raise ValueError("Expected EP1 interrupt OUT/IN, equal 64/512-byte packets, bInterval=4")
    device.set_configuration(1)
    print(f"EP1 interrupt OUT: {payload.hex()}, timeout={timeout_ms} ms", flush=True)
    started = time.monotonic()
    try:
        written = device.write(0x01, payload, timeout=timeout_ms)
    finally:
        print(f"OUT call elapsed: {time.monotonic() - started:.3f} s", flush=True)
    if written != len(payload):
        raise ValueError(f"Short OUT: {written}/{len(payload)} bytes; no retry")
    print("OUT completed; reading EP1 interrupt IN", flush=True)
    actual = bytes(device.read(0x81, endpoints[0x81].wMaxPacketSize, timeout=timeout_ms))
    if actual != payload:
        raise ValueError(f"Loopback mismatch: expected {payload.hex()}, received {actual.hex()}")
    print(f"PASS: EP1 IN echoed {actual.hex()}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--product-id", type=lambda value: int(value, 0), default=0x0007)
    parser.add_argument("--byte", type=lambda value: int(value, 0), default=0x20)
    parser.add_argument("--timeout-ms", type=int, default=5000)
    args = parser.parse_args()
    if not 0 <= args.byte <= 255 or args.timeout_ms <= 0 or not 0 <= args.product_id <= 65535:
        parser.error("Byte must be 0..255, PID 0..65535 and timeout positive")
    import usb.core
    import usb.util

    if sys.platform == "win32":
        import libusb_package
        devices = list(libusb_package.find(find_all=True, idVendor=0x0424,
                                           idProduct=args.product_id))
    else:
        devices = list(usb.core.find(find_all=True, idVendor=0x0424,
                                     idProduct=args.product_id))
    if len(devices) != 1:
        print(f"FAIL: expected one matching device, found {len(devices)}", file=sys.stderr)
        return 1
    device = devices[0]
    try:
        loopback(device, bytes([args.byte]), args.timeout_ms)
        return 0
    except (usb.core.USBError, ValueError, NotImplementedError) as error:
        print(f"FAIL: {error}; backend code={getattr(error, 'backend_error_code', None)}; "
              "no retry. Check MCU UART for the receive log.", file=sys.stderr)
        return 1
    finally:
        usb.util.dispose_resources(device)


if __name__ == "__main__":
    raise SystemExit(main())
