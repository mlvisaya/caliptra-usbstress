# Licensed under the Apache-2.0 license
"""Reproduce fixed CST1 profiles and optionally read bounded firmware RAM traces."""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import struct
import time

from usb_stress import PyUsbTransport, Settings, StressError
from usb_stress_endpoints import EndpointProfile

FIELDS = ("sequence", "event", "alternate", "endpoints", "intstat", "inten",
          "epskip", "toggle", "out_descriptor", "in_descriptor",
          "out_word0", "out_word1", "in_word0", "in_word1", "devcmdstat", "cycle_low")
EVENTS = {1: "trace_start", 2: "out_armed", 3: "in_armed",
          4: "out_complete_before_copy", 5: "after_copy", 6: "in_complete", 7: "freeze"}
PROFILES = (
    EndpointProfile(1, 1, 2, 2, 1),
    EndpointProfile(11, 12, 2, 2, 42),
    EndpointProfile(11, 12, 3, 2, 44),
)


def read_trace(transport: PyUsbTransport) -> list[dict]:
    meta = transport.control_read(0x66, 8)
    if len(meta) != 8 or meta[0] != 1 or meta[1] > 32 or meta[3] != 16:
        raise StressError(f"Invalid RAM trace header: {meta.hex()}")
    records = []
    for index in range(meta[1]):
        data = transport.standard_read(0xc0, 0x65, index, 0, 64)
        if len(data) != 64:
            raise StressError(f"Truncated trace record {index}: {len(data)}")
        record = dict(zip(FIELDS, struct.unpack("<16I", data)))
        record["event_name"] = EVENTS.get(record["event"], "unknown")
        record["out_first8"] = data[40:48].hex()
        record["in_first8"] = data[48:56].hex()
        records.append(record)
    return records


def transfer_case(transport: PyUsbTransport, profile: EndpointProfile, case: dict) -> None:
    started = time.monotonic()
    try:
        case["written"] = transport.endpoint_write(profile.out_endpoint, b"test")
        actual = transport.endpoint_read(profile.in_endpoint | 0x80, 512)
        case["actual"] = actual.hex()
        if case["written"] != 4 or actual != b"test":
            raise StressError(f"Payload mismatch: wrote {case['written']}, received {actual.hex()}")
        case["status"] = "PASS"
    except (StressError, OSError) as error:
        case["error"] = str(error)
    case["elapsed_seconds"] = time.monotonic() - started


def compare_alternates(transport: PyUsbTransport, iterations: int, results: list[dict]) -> None:
    profile = PROFILES[0]
    for phase, switching in (("steady", False), ("switching", True), ("steady_repeat", False)):
        transport.set_alternate(0)
        transport.control_write(0x5e, value=1)
        transport.set_alternate(1)
        # Establish the same explicit host/device DATA0 state for every phase.
        transport.clear_halt(1)
        transport.clear_halt(0x81)
        abort_phase = False
        for iteration in range(iterations):
            if switching:
                transport.set_alternate(0)
                transport.set_alternate(1)
            for packet in range(2):
                case = dict(phase=phase, switching=switching, iteration=iteration,
                            packet=packet, trace_enabled=False, expected=b"test".hex(), status="FAIL")
                transfer_case(transport, profile, case)
                results.append(case)
                print(f"{phase} iteration={iteration} packet={packet} "
                      f"{case['status']} {case.get('error', '')}", flush=True)
                if "actual" not in case:
                    # Completion is ambiguous; do not send more data until the
                    # next phase explicitly tears down/reselects the alternate.
                    abort_phase = True
                    break
            if abort_phase:
                break


def diagnose(transport: PyUsbTransport, iterations: int, traced: bool,
             results: list[dict], ep1_only: bool = False) -> None:
    try:
        for profile in PROFILES[:1] if ep1_only else PROFILES:
            for iteration in range(iterations):
                transport.set_alternate(0)
                transport.control_write(0x5e, value=1)
                if ep1_only:
                    transport.set_alternate(1)
                else:
                    transport.select_endpoint_profile(profile)
                if traced:
                    transport.control_write(0x64, value=0)
                for packet in range(2):
                    case = dict(profile=asdict(profile), iteration=iteration,
                                packet=packet, trace_enabled=traced,
                                expected=b"test".hex(), status="FAIL")
                    transfer_case(transport, profile, case)
                    if traced and (packet == 1 or case["status"] == "FAIL"):
                        try:
                            transport.control_write(0x64, value=1)
                            case["trace"] = read_trace(transport)
                        except (StressError, OSError) as error:
                            case["trace_error"] = str(error)
                            case["status"] = "FAIL"
                    results.append(case)
                    print(f"alt={profile.alternate} iteration={iteration} packet={packet} "
                          f"{case['status']} {case.get('error', '')}", flush=True)
                    if case["status"] == "FAIL":
                        break
    finally:
        if ep1_only:
            transport.set_alternate(1)
        else:
            transport.select_endpoint_profile(EndpointProfile(1, 1, 2, 2))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--product-id", type=lambda value: int(value, 0), default=7)
    parser.add_argument("--iterations", type=int, default=5)
    parser.add_argument("--trace", action="store_true")
    parser.add_argument("--ep1-only", action="store_true",
                        help="Use only legacy EP1 bulk controls; suitable for firmware A/B tests")
    parser.add_argument("--compare-alternates", action="store_true",
                        help="EP1 steady/switching/steady comparison, without per-pair mode changes")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if not 1 <= args.iterations <= 100:
        parser.error("--iterations must be in 1..100")
    if args.compare_alternates and args.trace:
        parser.error("--compare-alternates requires tracing disabled")
    report = dict(product_id=args.product_id, traced=args.trace, ep1_only=args.ep1_only,
                  compare_alternates=args.compare_alternates, status="FAIL", cases=[])
    args.report.parent.mkdir(parents=True, exist_ok=True)
    with args.report.open("x", encoding="utf-8") as output:
        transport = None
        try:
            settings = Settings.cst1(vendor_id=0x424, product_id=args.product_id)
            transport = PyUsbTransport.open(0x424, args.product_id, 15, 2000, settings)
            report["capabilities_hex"] = transport.control_read(0x5d, 16).hex()
            report["configuration_total_length"] = int.from_bytes(
                transport.standard_read(0x80, 6, 0x200, 0, 9)[2:4], "little")
            if args.compare_alternates:
                compare_alternates(transport, args.iterations, report["cases"])
            else:
                diagnose(transport, args.iterations, args.trace, report["cases"], args.ep1_only)
            if all(case["status"] == "PASS" for case in report["cases"]):
                report["status"] = "PASS"
        except (StressError, OSError) as error:
            report["error"] = str(error)
        finally:
            if transport is not None:
                try:
                    transport.close()
                except (StressError, OSError) as error:
                    report["close_error"] = str(error)
                    report["status"] = "FAIL"
            json.dump(report, output, indent=2)
            output.write("\n")
    return int(report["status"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
