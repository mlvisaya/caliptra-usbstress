# Experimental CST1 static endpoint sweep

## Separate ISO loopback

New stress firmware appends an isolated EP1 ISO OUT/IN alternate, selected by
the separate GUI/CLI `iso_loopback` item. At the 14-endpoint limit it is
alternate 86: the new table has 87 alternates and 1,996 bytes, while the
bulk/interrupt sweep still executes exactly the original 84 profiles.
Older version 5 images with 86 alternates remain supported by this host.
Capability bit 5 and vendor status `0x68` distinguish the new ISO support;
see [host instructions](./README.md) for the one-packet 512-byte flow and the
current Windows-versus-Linux validation limits.

## Runtime reset-handshake validation (2026-12-10)

With the SDK's interrupt DATA0-reset handshake and the version 5
fixed-direction/same-number descriptor table, both MCUs passed
all 84 endpoint-sweep profiles: seed 19 with one payload iteration and seed 20
with two. Each run included all 56 same-number and 28 different-number profiles,
all four bulk/interrupt combinations (21 profiles each), and EP1.

The zero-length case temporarily disabled during debugging is restored:
full HS sweep lengths are 0, 1, 511, 512 and 513, followed by halt/clear and
alternate teardown/recovery. No filters/skips were applied. Tests ran one MCU
at a time; this does not establish concurrent/full-speed/reconnect coverage.
Earlier failure observations below refer to images without the corrected
interrupt encoding and reset handshake. Earlier handoff ZIPs are unchanged.
The handshake is now automatic for interrupt endpoints in new SDK builds;
the temporary workaround enable/bypass flags are no longer required or supported.
Fresh runtime builds without those flags passed both full runs again on both
MCUs (84/84 profiles per device/run).

## Combined same/different profiles (version 5)

The combined firmware retains different-number alternates 2-29: OUT1/IN2,
OUT3/IN4, through OUT13/IN14, with four traffic combinations each. It appends
all four combinations for every same-number pair EP1/EP1 through EP14/EP14:
EP2 uses alternates 30-33, EP1 uses 34-37, and EP3 through EP14 use 38-85.
Alternate 30 remains the version 4 EP2 bulk baseline. Alternate 0 stays inactive;
alternate 1 stays legacy EP1 bulk. There are 84 sweep profiles, 86 alternates,
and 1,973 descriptor bytes on the full controller.

Select pairing and traffic filters independently in the GUI or CLI. Same-number
interrupt and mixed profiles require this version 5 firmware; the host still
supports older versions 2-4. EP1 exclusion leaves 76 version 5 sweep profiles.
Only one pair is active at once; no reflash is needed between profile choices.
Different-number coverage is the seven existing adjacent pairs, not all x/y
permutations. Build both MCU runtimes with `test-usb-fixed-endpoint-directions`
(MCU1 loader option `--fixed-endpoint-directions`).

The expanded table has software tests and builds. Before the EPCONFIG/reset
correction, on HTG940 both MCUs were
verified live with 86 alternates and 1,973 descriptor bytes. With Windows/PyUSB,
seed 19, one iteration, EP1 included and each MCU tested separately:

| Filter | MCU0 | MCU1 |
|---|---|---|
| Same-number bulk/bulk | 14/14 passed | 14/14 passed |
| Same-number interrupt/interrupt | First profile EP2/EP2 failed | First profile EP2/EP2 failed |
| Different-number bulk/bulk | 7/7 passed | 7/7 passed |
| Different-number interrupt/interrupt | First profile EP5/EP6 failed | First profile EP5/EP6 failed |

Interrupt failures returned host `Errno 32: Pipe error` after about five
seconds; remaining profiles were not run. Passing profiles covered loopback
lengths 0, 1, 511, 512 and 513, halt/clear and alternate teardown/recovery.
Both devices were restored to alternate 1. Mixed-type profiles were not
tested. This is not a fix for observed interrupt errors or earlier intermittent
bulk corruption, nor proof that a pipe error represents a device STALL.

## Earlier firmware layouts

The temporary firmware variant with status version 3 uses fixed directions:
odd OUT/even IN, one adjacent pair per group of four alternates. It advertises
30 alternates total for endpoint numbers 1-14, including the inactive alternate
0 and legacy EP1 OUT/IN alternate 1. The GUI/CLI detects versions 2/3
automatically; the seed still changes only profile order. With EP1 excluded,
the fixed-direction variant tests 24 profiles instead of 28. Existing version 2
firmware continues to use the original 56-profile mapping.

Status version 4 extends the fixed-direction experiment with one additional
alternate: EP2 OUT/EP2 IN bulk, alternate 30 on the 1-14 layout. All other
alternate numbers stay unchanged. There are 31 alternates total, including the
inactive and legacy EP1 alternates. The sweep includes this explicit
same-number baseline; EP1 exclusion leaves 25 profiles. This exception is
for comparison, not a change to the original odd-OUT/even-IN profiles.

Select `endpoint_sweep` explicitly in the GUI or CLI. Firmware must advertise
the static sweep feature (capability bit 4, status request 0x63 version 2-5)
and all endpoint alternates from initial enumeration. Ordinary CST1 firmware
and its EP1 bulk defaults are unchanged.

```shell
python usb_stress.py --profile cst1 --vendor-id 0x0424 --product-id 0x0007 \
  --tests endpoint_sweep --seed 19 --iterations 2 --report sweep.json
```

The seed randomizes the test order and payloads, not the descriptors. Each
supported endpoint number/direction is exercised with bulk and interrupt types
using standard SET_INTERFACE. The host checks cached endpoint descriptors and
firmware status after selection. No port reset or runtime descriptor change
is involved. One IN/OUT pair is active per alternate, and direction types may
differ. Reports record the executed alternates; legacy alternate 1 is restored.
The GUI's "select all" excludes this opt-in sweep.

To exclude endpoint 1 from the data sweep, check **Endpoint sweep: exclude
profiles using OUT1 or IN1**, or pass `--sweep-skip-ep1`. The seed/order and
original profile numbers are preserved; any profile using either direction
of EP1 is skipped. On the general version 2 layout this leaves 48 profiles.
Initial setup and final restoration still use alternate 1, but the filtered
sweep sends no data through EP1. This option does not change ordinary tests
such as `loopback`, which still use EP1.

Run PID 0007 and 0008 independently before concurrent qualification. Tests
that assume a two-alternate configuration (notably the legacy Chapter 9 shape
checks) should use the ordinary firmware layout.

ISO/high-bandwidth, all endpoints active simultaneously, explicit DATA1
forcing and async-disable wakeup are not implemented. Interrupt transfers
use PyUSB's descriptor-selected interrupt path, not bulk-only async queues.
This is not USB compliance certification.

## Sweep filters

The GUI's **Endpoint sweep filters** apply only to `endpoint_sweep`:

- Pairing `same`: EPx OUT -> EPx IN only; older firmware includes legacy EP1 as a baseline.
- Pairing `different`: EPx OUT -> EPy IN, x != y.
- Pairing `any` (default): either, among advertised sweep alternates.
- Traffic `bulk`: bulk OUT/bulk IN only.
- Traffic `interrupt`: interrupt OUT/interrupt IN only.
- Traffic `mixed`: bulk OUT/interrupt IN or interrupt OUT/bulk IN.
- Traffic `all` (default): all four combinations.

Filters combine with EP1 exclusion. No matching advertised profiles is an
explicit error, not a skipped/passing run. Version 5 firmware offers all four
traffic combinations for each same-number pair. Version 4 firmware offers
same-number bulk pairs EP1/EP1 and EP2/EP2 only. Legacy EP1 alternate 1 is added
only for older firmware when explicitly choosing `same`; version 5 uses its
dedicated same-number sweep alternates without duplicating that baseline.

CLI equivalents:

```shell
python usb_stress.py --profile cst1 --vendor-id 0x0424 --product-id 0x0007 \
  --tests endpoint_sweep --sweep-pairing same --sweep-traffic interrupt \
  --seed 19 --iterations 1 --report same-interrupt.json
```

Add `--sweep-skip-ep1` to test only EP2/EP2 on version 4 firmware.
Changing GUI filters does not add endpoint profiles to older firmware.

Historical HTG940 validation before the correction: Windows sees the full static alternate table on
both MCUs, but interrupt OUT fails with pipe/timeout errors; additional bulk
testing also observed an intermittent short-payload mismatch. The sweep fails
explicitly and restores alternate 1; full endpoint qualification is pending.

## Fixed-profile reproducer

The trace-capable sweep firmware provides an opt-in bounded RAM trace.
Run one MCU at a time, first without tracing, then with it:

```shell
python usb_stress_diagnose.py --product-id 0x0007 --iterations 5 --report baseline.json
python usb_stress_diagnose.py --product-id 0x0007 --iterations 5 --trace --report traced.json
```

Use distinct output files (existing reports are never overwritten), and PID
0008 for MCU1. Profiles are fixed: alternate 1 EP1 bulk/bulk, alternate 42
EP11 bulk/EP12 bulk, alternate 44 EP11 interrupt/EP12 bulk. Each new session
sends the exact four-byte payload `74 65 73 74` twice, separating first and
subsequent packets. A failed transfer is recorded without replay; the next
iteration explicitly tears down/reselects the alternate. The default alternate
is restored at exit.

Traced runs read firmware SRAM/descriptors through EP0 only after the pair or
failure. Trace snapshots are sequential, not atomic, and MMIO sampling adds
timing overhead. They can localize where corruption is first visible, but
cannot prove wire-level ACK/NAK/STALL behavior; a bus analyzer/ILA is the next
step for that distinction.

For comparison against older firmware without sweep/trace controls, use
`--ep1-only` without `--trace`. That path uses only the legacy alternate 0/1
and loopback control, and records the capability bytes and configuration
descriptor length so the tested image/layout can be checked:

```shell
python usb_stress_diagnose.py --product-id 0x0007 --iterations 50 \
  --ep1-only --report old-firmware-baseline.json
```
