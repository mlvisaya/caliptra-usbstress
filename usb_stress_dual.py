#!/usr/bin/env python3
# Licensed under the Apache-2.0 license
"""Coordinated dual-device CST1 workloads for the shared CLI and GUI."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime, timezone
import itertools
import json
import random
import threading
import time
from types import SimpleNamespace

from usb_stress import PROGRESS_PREFIX, PyUsbTransport, Suite, StressError, pattern, check_data
from usb_stress_config import Settings
from usb_stress_endpoints import profiles


def advertised(s):
    raw = s.transport.control_read(0x63, 8)
    if len(raw) != 8 or raw[0] not in (2, 3, 4, 5):
        raise StressError("Unsupported endpoint mapping")
    return profiles(raw[1], raw[2], s.seed, fixed_directions=raw[0] in (3, 4, 5),
                    same_ep2=raw[0] == 4, same_endpoints=raw[0] == 5)


def profile_case(s, p, halt=False, random_lengths=False):
    t = s.transport
    m = s.caps.packet_size
    lengths = [0, 1, m - 1, m, m + 1, 4 * m]
    if random_lengths:
        rng = random.Random(s.seed + p.alternate)
        lengths += [rng.randrange(4 * m + 1) for _ in range(8)]

    def echo(data):
        for offset in range(0, max(1, len(data)), m):
            chunk = data[offset:offset + m]
            if t.endpoint_write(p.out_endpoint, chunk) != len(chunk):
                raise StressError("Short endpoint write")
            check_data(t.endpoint_read(p.in_endpoint | 128, m), chunk, "profile echo")

    for i, n in enumerate(lengths):
        echo(pattern(s.seed + p.alternate * 100 + i, n))
    if halt:
        for ep in (p.out_endpoint, p.in_endpoint | 128):
            t.halt(ep)
            if not t.halted(ep):
                raise StressError("HALT not set")
            t.clear_halt(ep)
            if t.halted(ep):
                raise StressError("HALT not cleared")
        t.set_alternate(0)
        t.select_endpoint_profile(p)
        echo(pattern(s.seed, 31))
    return dict(profile=asdict(p), lengths=lengths, halt_clear=halt)


def control_lengths(s):
    rng = random.Random(s.seed)
    lengths = [0, 1, 31, 32, 63, 64, 65, 127, 128, 255, 256, 511, 512, 513, 1023, 1024]
    lengths += [rng.randrange(s.caps.control_max + 1) for _ in range(32)]
    for i, n in enumerate(lengths):
        if n > s.caps.control_max:
            raise StressError("Control length exceeds capability")
        data = pattern(s.seed + i, n)
        s.transport.control_write(0x5b, data)
        check_data(s.transport.control_read(0x5c, n), data, "control echo")
        if 0 < n < s.caps.control_max:
            check_data(s.transport.control_read(0x5c, n + 1), data, "control short response")
    return dict(lengths=lengths, coverage="CST1 EP0, not OCP recovery")


def bulk_lengths(s):
    m = s.caps.packet_size
    rng = random.Random(s.seed)
    s.sizes = [1, m - 1, m, m + 1, 2 * m, 4 * m, 8 * m] + [rng.randint(1, 8 * m) for _ in range(16)]
    result = s.bulk()
    return dict(result, lengths=s.sizes,
                coverage="OUT byte accounting and zero-source IN; not multi-packet echo")


def matrix_pairs(a, b):
    # All advertised profiles represented, plus Cartesian same-number bulk pairs.
    aa = sorted(a, key=lambda p: p.alternate)
    bb = sorted(b, key=lambda p: p.alternate)
    pairs = [(aa[i % len(aa)], bb[i % len(bb)]) for i in range(max(len(aa), len(bb)))]
    x = [p for p in aa if p.out_endpoint == p.in_endpoint and p.out_type == p.in_type == 2]
    y = [p for p in bb if p.out_endpoint == p.in_endpoint and p.out_type == p.in_type == 2]
    pairs += list(itertools.product(x, y))
    return list(dict.fromkeys(pairs))


def run_pair(pool, functions):
    barrier = threading.Barrier(2, timeout=30)

    def worker(fn):
        start = None
        try:
            barrier.wait()
            start = time.monotonic()
            return dict(status="PASS", details=fn(), start=start, end=time.monotonic())
        except Exception as e:
            return dict(status="FAIL", error=f"{type(e).__name__}: {e}", start=start, end=time.monotonic())

    futures = [pool.submit(worker, fn) for fn in functions]
    results = [f.result() for f in futures]
    starts = [r["start"] for r in results]
    overlap = (max(0, min(r["end"] for r in results) - max(starts))
               if all(x is not None for x in starts) else 0)
    return dict(devices=results, host_window_overlap_seconds=overlap,
                status="PASS" if all(r["status"] == "PASS" for r in results) and overlap > 0 else "FAIL")


def execute(name, s, pool, args):
    def pair(f, g=None):
        return run_pair(pool, [lambda: f(s[0]), lambda: (g or f)(s[1])])

    methods = {
        "dual_queued_bulk": "queued_bulk",
        "dual_queued_control": "queued_control",
        "dual_interrupt_registers": "interrupt_registers",
        "dual_frame_numbers": "frame_numbers",
        "dual_soak": "soak",
    }
    if name in methods:
        if name == "dual_frame_numbers":
            for q in s:
                q.duration = args.frame_duration
        if name == "dual_soak":
            for q in s:
                q.duration = args.duration
        return pair(lambda q: getattr(q, methods[name])())
    if name in ("dual_mixed_traffic", "dual_cancel_traffic"):
        f = lambda q: q.queued_control() if name == "dual_mixed_traffic" else q.cancel()
        g = lambda q: q.queued_bulk()
        cases = [pair(f, g), pair(g, f)]
    elif name in ("dual_endpoint_matrix", "dual_halt_clear_sweep", "interrupt_length_randomization"):
        a, b = map(advertised, s)
        if name == "dual_endpoint_matrix":
            pairs = matrix_pairs(a, b)
        else:
            if name == "interrupt_length_randomization":
                a = [p for p in a if 3 in (p.out_type, p.in_type)]
                b = [p for p in b if 3 in (p.out_type, p.in_type)]
            if not a or not b:
                raise StressError("No eligible profiles")
            pairs = list(zip(sorted(a, key=lambda p: p.alternate),
                             sorted(b, key=lambda p: p.alternate), strict=True))
        cases = []
        for i, (p, q) in enumerate(pairs):
            # Configure both devices before traffic barrier, then exercise selected profiles.
            def prep(suite, profile):
                suite.transport.set_alternate(0)
                suite.transport.control_write(0x5e, value=1)
                suite.transport.select_endpoint_profile(profile)

            prep(s[0], p)
            prep(s[1], q)
            r = run_pair(pool, [
                lambda: profile_case(s[0], p, name == "dual_halt_clear_sweep",
                                     name == "interrupt_length_randomization"),
                lambda: profile_case(s[1], q, name == "dual_halt_clear_sweep",
                                     name == "interrupt_length_randomization"),
            ])
            r["alternates"] = [p.alternate, q.alternate]
            cases.append(r)
            print(f'  {name} {i + 1}/{len(pairs)} alt {p.alternate}/{q.alternate}: {r["status"]}', flush=True)
            if r["status"] == "FAIL":
                break
        return dict(status="PASS" if len(cases) == len(pairs) and all(c["status"] == "PASS" for c in cases)
                    else "FAIL", cases=cases, planned_pairs=len(pairs), completed_pairs=len(cases))
    elif name == "bulk_multipacket_randomization":
        return pair(bulk_lengths)
    elif name == "control_length_randomization":
        return pair(control_lengths)
    elif name == "iso_repeated_loopback":
        cases = []
        for i in range(args.iso_repeats):
            for q in s:
                q.seed += 1
            cases.append(pair(lambda q: q.iso_loopback()))
            print(f'  ISO {i + 1}/{args.iso_repeats}: {cases[-1]["status"]}', flush=True)
            if cases[-1]["status"] == "FAIL":
                break
    else:
        raise ValueError(name)
    return dict(status="PASS" if all(c["status"] == "PASS" for c in cases) else "FAIL", cases=cases)


def run(settings, report_path, progress_events=False):
    """Run opt-in dual workloads using the shared CLI/GUI report contract."""
    args = SimpleNamespace(duration=settings.duration, frame_duration=5, iso_repeats=10)
    report = dict(schema_version=1, started_utc=datetime.now(timezone.utc).isoformat(),
                  parameters=asdict(settings), overall="FAIL", tests=[
                      dict(name=n, status="NOT_RUN", subtests=[]) for n in settings.tests],
                  unsupported_coverage=[
                      "Host workload overlap is not bus arbitration proof",
                      "All endpoints simultaneously active, explicit toggle/skip, async wakeup, DMA bases, FS/HBW ISO",
                  ])

    def progress(case):
        if progress_events:
            print(PROGRESS_PREFIX + json.dumps(case), flush=True)

    report_path.parent.mkdir(parents=True, exist_ok=True)
    interrupted = False
    with report_path.open("x", encoding="utf-8") as output:
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                for index, name in enumerate(settings.tests):
                    started = time.monotonic()
                    progress(dict(name=name, status="RUNNING"))
                    print(f"\n========== {name} ==========", flush=True)
                    transports, suites = [], []
                    result = dict(status="FAIL", error="interrupted")
                    try:
                        for i, pid in enumerate((7, 8)):
                            cfg = Settings.cst1(
                                vendor_id=0x0424, product_id=pid,
                                seed=(settings.seed + i * 100000) & 0xffffffff,
                                iterations=settings.iterations, queue_depth=settings.queue_depth,
                                timeout_ms=settings.timeout_ms, discovery_timeout=settings.discovery_timeout,
                                sizes=list(settings.sizes),
                            )
                            t = PyUsbTransport.open(0x0424, pid, cfg.discovery_timeout, cfg.timeout_ms, cfg)
                            transports.append(t)
                            suites.append(Suite(t, cfg.iterations, cfg.sizes, cfg.seed,
                                                args.duration, cfg.queue_depth, cfg))
                        result = execute(name, suites, pool, args)
                        result["capabilities"] = [asdict(q.caps) for q in suites]
                    except KeyboardInterrupt:
                        interrupted = True
                    except Exception as error:
                        result = dict(status="FAIL", error=f"{type(error).__name__}: {error}")
                    finally:
                        for t in transports:
                            try:
                                t.close()
                            except Exception as error:
                                result["status"] = "FAIL"
                                result.setdefault("cleanup_errors", []).append(str(error))
                    status = result.pop("status")
                    case = dict(name=name, status=status, elapsed_seconds=time.monotonic() - started,
                                details=result, subtests=[])
                    if status == "FAIL":
                        case["error"] = result.get("error", "Dual workload or cleanup failed; see details")
                    report["tests"][index] = case
                    progress(case)
                    print(f"RESULT {name}: {status}", flush=True)
                    output.seek(0)
                    json.dump(report, output, indent=2)
                    output.truncate()
                    output.flush()
                    if interrupted:
                        break
        finally:
            report["overall"] = "PASS" if all(c["status"] == "PASS" for c in report["tests"]) else "FAIL"
            output.seek(0)
            json.dump(report, output, indent=2)
            output.truncate()
    print(f"Report: {report_path}", flush=True)
    return 130 if interrupted else (0 if report["overall"] == "PASS" else 1)
