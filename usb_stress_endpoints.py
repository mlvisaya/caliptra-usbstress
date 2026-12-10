# Licensed under the Apache-2.0 license
"""Seeded bulk/interrupt sweep using statically advertised alternate settings."""

from __future__ import annotations

from dataclasses import dataclass
import random


@dataclass(frozen=True)
class EndpointProfile:
    out_endpoint: int
    in_endpoint: int
    out_type: int
    in_type: int
    alternate: int = 1


def profiles(out_max: int, in_max: int, seed: int,
             fixed_directions: bool = False, same_ep2: bool = False,
             same_endpoints: bool = False) -> list[EndpointProfile]:
    if not 1 <= out_max <= 14 or not 1 <= in_max <= 14:
        raise ValueError(f"Unsupported controller endpoint limits: {out_max}/{in_max}")
    rng = random.Random(seed)
    pairs = min((out_max + 1) // 2, in_max // 2) if fixed_directions else out_max
    result = [
        EndpointProfile(2 * n + 1 if fixed_directions else n + 1,
                        2 * n + 2 if fixed_directions else (n + 1) % in_max + 1,
                        out_type, in_type, 2 + n * 4 + kind)
        for n in range(pairs)
        for kind, (out_type, in_type) in enumerate([(2, 2), (2, 3), (3, 2), (3, 3)])
    ]
    if same_ep2:
        if not fixed_directions or min(out_max, in_max) < 2:
            raise ValueError("EP2 baseline requires fixed mapping and both EP2 directions")
        result.append(EndpointProfile(2, 2, 2, 2, 2 + pairs * 4))
    if same_endpoints:
        if not fixed_directions or same_ep2:
            raise ValueError("Full same-endpoint profiles require fixed mapping without EP2-only mode")
        endpoints = list(range(1, min(out_max, in_max) + 1))
        if len(endpoints) >= 2:
            endpoints[0], endpoints[1] = endpoints[1], endpoints[0]
        result.extend(
            EndpointProfile(endpoint, endpoint, out_type, in_type,
                            2 + pairs * 4 + n * 4 + kind)
            for n, endpoint in enumerate(endpoints)
            for kind, (out_type, in_type) in enumerate([(2, 2), (2, 3), (3, 2), (3, 3)])
        )
    rng.shuffle(result)
    return result


def filter_profiles(selected: list[EndpointProfile], skip_ep1: bool,
                    pairing: str, traffic: str) -> list[tuple[int, EndpointProfile]]:
    if pairing not in ("any", "same", "different"):
        raise ValueError(f"Unknown sweep pairing: {pairing}")
    if traffic not in ("all", "bulk", "interrupt", "mixed"):
        raise ValueError(f"Unknown sweep traffic: {traffic}")
    return [
        (number, profile) for number, profile in enumerate(selected)
        if (not skip_ep1 or (profile.out_endpoint != 1 and profile.in_endpoint != 1))
        and (pairing == "any" or (profile.out_endpoint == profile.in_endpoint) == (pairing == "same"))
        and (traffic == "all"
             or (traffic == "bulk" and profile.out_type == profile.in_type == 2)
             or (traffic == "interrupt" and profile.out_type == profile.in_type == 3)
             or (traffic == "mixed" and profile.out_type != profile.in_type))
    ]


def sweep(transport, iterations: int, seed: int, subtest, skip_ep1: bool = False,
          pairing: str = "any", traffic: str = "all") -> dict:
    # Local import avoids a cycle: the main suite loads this module on demand.
    from usb_stress import StressError

    status = transport.control_read(0x63, 8)
    if len(status) != 8 or status[0] not in (2, 3, 4, 5):
        raise StressError("Firmware lacks a supported static endpoint-alternate sweep")
    if not 1 <= status[1] <= 14 or not 1 <= status[2] <= 14:
        raise StressError(f"Invalid sweep endpoint limits: {status[1]}/{status[2]}")
    selected = profiles(status[1], status[2], seed, fixed_directions=status[0] in (3, 4, 5),
                        same_ep2=status[0] == 4, same_endpoints=status[0] == 5)
    if pairing == "same" and status[0] != 5:
        # Alternate 1 is advertised by every CST1 peer but is not part of the
        # randomized sweep by default. Include it for explicit baseline comparisons.
        selected.append(EndpointProfile(1, 1, 2, 2))
    eligible = filter_profiles(selected, skip_ep1, pairing, traffic)
    if not eligible:
        raise StressError("Sweep filters leave no advertised endpoint profiles to test: "
                          f"pairing={pairing}, traffic={traffic}, skip_ep1={skip_ep1}. "
                          "Same-number interrupt/mixed profiles may require different firmware.")
    completed = []
    try:
        for number, profile in eligible:
            with subtest(f"Profile {number}: OUT{profile.out_endpoint}/{profile.out_type} "
                         f"IN{profile.in_endpoint}/{profile.in_type}"):
                transport.set_alternate(0)
                transport.control_write(0x5e, value=1)  # loopback
                packet_size = transport.select_endpoint_profile(profile)
                sizes = (0, 1, packet_size - 1, packet_size, packet_size + 1)
                for iteration in range(iterations):
                    for length in sizes:
                        payload = bytes((seed + number * 13 + iteration + n) & 255
                                        for n in range(length))
                        # Explicit packet scheduling bounds loopback storage and
                        # supports interrupt endpoints without a bulk-only queue.
                        chunks = [payload[n:n + packet_size]
                                  for n in range(0, length, packet_size)] or [b""]
                        for chunk in chunks:
                            written = transport.endpoint_write(profile.out_endpoint, chunk)
                            actual = transport.endpoint_read(profile.in_endpoint | 0x80,
                                                             packet_size)
                            if written != len(chunk) or actual != chunk:
                                raise StressError(f"Profile {number} payload mismatch "
                                                  f"at length {length}, iteration {iteration}")
                # Exercise halt/clear and endpoint skip through alternate teardown.
                for endpoint in (profile.out_endpoint, profile.in_endpoint | 0x80):
                    transport.halt(endpoint)
                    if not transport.halted(endpoint):
                        raise StressError(f"Endpoint {endpoint:#x} did not halt")
                    transport.clear_halt(endpoint)
                    if transport.halted(endpoint):
                        raise StressError(f"Endpoint {endpoint:#x} remained halted")
                transport.set_alternate(0)
                transport.select_endpoint_profile(profile)
                marker = b"DATA0 after alternate"
                transport.endpoint_write(profile.out_endpoint, marker)
                if transport.endpoint_read(profile.in_endpoint | 0x80, packet_size) != marker:
                    raise StressError("Endpoint toggle/skip recovery payload mismatch")
                completed.append(dict(alternate=profile.alternate, out=profile.out_endpoint,
                                      incoming=profile.in_endpoint, out_type=profile.out_type,
                                      in_type=profile.in_type, packet_size=packet_size))
    finally:
        # Restore legacy EP1 bulk descriptors before any ordinary CST1 test.
        transport.select_endpoint_profile(EndpointProfile(1, 1, 2, 2))
        transport.set_alternate(1)
    return dict(seed=seed, mapping_version=status[0], profiles=completed,
                pairing=pairing, traffic=traffic, skip_ep1=skip_ep1,
                skipped_profiles=len(selected) - len(eligible),
                unsupported=["isochronous", "high-bandwidth", "all endpoints active at once",
                             "async-disable wakeup", "explicit DATA1 set"])
