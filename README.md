# USB Stress

A standalone Python USB stress application with a command-line interface and
Tkinter desktop GUI. It supports configurable USB devices and an optional CST1
test-firmware profile. It does **not** import, build, or require the Caliptra MCU
repository, FPGA tools, or UART scripts.

The repository name is historical; generic mode is not Caliptra-specific.
This is a USB test utility, not a port of Linux `usbtest.ko`, Microsoft MUTT
USBStress, or a USB-IF certification suite.

## Install

Python 3.10 or newer:

```sh
python -m pip install -e .
```

Alternatively, install `requirements.txt` and run the scripts directly.
The CLI needs libusb; the Windows wheels include it. On Linux, install the
distribution's libusb runtime and grant access to **only the intended device**
using an appropriate udev rule. The application does not automatically detach
kernel drivers; unbind the intended test interface yourself when necessary.

The GUI needs Tcl/Tk:

- Windows: enable **Tcl/Tk and IDLE** in the official Python installer.
- Debian/Ubuntu: install `python3-tk`.
- A graphical desktop is required. WSL without a GUI display can still launch
  the application using the Windows Python executable.

On Windows, install **WinUSB** or **libusbK** for the intended test-device
interface with [Zadig](https://zadig.akeo.ie/). `port_cycle` additionally requires
Windows and libusbK, including its native DLL. Do not replace a hub, host
controller, keyboard/mouse, or UART driver.

## GUI

```sh
python usb_stress_gui.py
# or, after installation:
usbstress-gui
```

1. Choose **generic** or click **CST1 lab preset**.
   Selecting **cst1** from the Profile dropdown applies its required configuration,
   interface, alternate settings and endpoints while preserving the selected
   device, workload and compatible test selections.
2. Select a connected device from the discovered-device dropdown. Discovery runs
   at startup; **Refresh devices** rescans without blocking the GUI. The list shows
   product name, VID/PID, bus/address, and serial when available, and fills in the
   IDs automatically. No device is selected automatically and no test is started.
   Inaccessible strings are marked with a warning; driver/permission setup may
   still be required. Discovery only reads descriptors, never claims interfaces
   or changes configurations. Confirm configuration, interface, alternates, and
   bulk endpoint addresses yourself. Manual ID entry remains available.
   Numeric fields accept decimal or `0x` hexadecimal.
   The selected bus/address distinguishes devices sharing VID/PID even without
   serial numbers. Addresses are session-specific: after unplug/replug, refresh
   and reselect rather than reusing a stale saved location. Port cycling
   rediscovers the uniquely matching VID/PID and updates its address.
3. For generic data tests, declare the device's behavior and explicitly
   authorize data writes/state changes.
4. Choose individual tests and workload settings. Unavailable tests are disabled.
   **Select compatible tests** deliberately excludes `port_cycle`,
   `endpoint_sweep` and `iso_loopback`; select those checkboxes explicitly.
5. Optionally save/load the configuration as JSON.
6. Run. The second tab updates each test to RUNNING, then PASS/FAIL immediately
   as events arrive, with an elapsed-time indicator during execution. Logs
   stream alongside the table. The final JSON report remains authoritative
   (including cleanup/report errors); live PASS events are per-test only.
   Expand a test row to inspect its key/value details, elapsed time and errors.
   Nested objects and lists expand into further child rows; existing JSON
   result fields are preserved.
   Each test group also lists its implemented subtests before execution. Expand
   the group to follow individual RUNNING/PASS/FAIL checks live, then expand a
   subtest for elapsed time, successful execution count and failure details.
   Repeated iterations update the same named subtest rather than adding one
   row per packet. Unreached checks remain NOT_RUN; the qualifier/other-speed
   checks that this suite only exercises at high speed show SKIP with a reason
   at full speed. Overall progress still counts top-level groups only.
   JSON test records include an additive `subtests` list with the same results.

   For example, `chapter9` lists device and truncated descriptors, configuration
   and bulk endpoint descriptors, GET_CONFIGURATION, device/interface/EP0
   GET_STATUS, language/interface strings, qualifier/other-speed configuration,
   alternate read-back, three invalid-descriptor STALL/recovery cases, and
   post-check bulk loopback. These are our CST1 subset, not USB3CV test IDs or
   a claim of full Chapter 9 compliance.
   The overall progress bar counts completed tests (PASS or FAIL), not bytes or
   predicted run time. The running test shows elapsed time in its table row.
   Aborted runs leave
   unexecuted tests uncounted rather than displaying 100%.
   Failed runs display an error dialog with the reason and report path after
   child-process cleanup, including discovery failures before tests start.

Each run uses an independent CLI child process and a snapshot of the settings,
so USB calls never block the GUI thread. Controls are disabled while running.
Stop requests graceful cancellation; if the child remains unresponsive it is
terminated after eight seconds. Forced termination is reported as an error:
USB cleanup and report completion cannot then be guaranteed. Only the owned
child process is stopped.

## CLI

No device is selected by default. Generic mode defaults to descriptor checks:

```sh
python usb_stress.py --vendor-id 0x1234 --product-id 0x5678
```

Use the exact configuration/interface/alternate for your device:

```sh
python usb_stress.py --profile generic --vendor-id 0x1234 --product-id 0x5678 \
  --interface 2 --alternate 0 --in-endpoint 0x83 --out-endpoint 0x03 \
  --behavior loopback --allow-data-tests --tests descriptors,loopback,soak \
  --iterations 4 --sizes 1,63,64,65,512 --duration 30 --report results/loopback.json
```

The CLI accepts the same JSON files as the GUI; explicit command-line values
override saved settings:

```sh
python usb_stress.py --config examples/cst1.json --iterations 4
```

On Windows use `py -3` instead of `python` if preferred. PowerShell commands
should be on one line or use PowerShell's backtick continuation, not `\`.

Reports are exclusively created, never overwritten. Default reports go into
`results/` beneath the current directory. Transfer/test failures return nonzero,
produce a FAIL report where possible, and leave remaining tests NOT_RUN.
Invalid configurations are rejected before USB discovery. A zero exit status
requires every selected test to pass.

## Device profiles and tests

### Generic

Only descriptor checks are enabled by default. Arbitrary USB endpoints are
**not** a promise that arbitrary data is safe to send: a production device
could interpret traffic as commands. Use cooperative test firmware.

| Test | Required device behavior |
|---|---|
| `descriptors` | Standard USB device/configuration descriptors |
| `bulk`, `duplex`, `queued_bulk` | OUT discards data, IN produces zeros |
| `halt` | Same source/sink behavior plus standard halt/clear-halt |
| `alternate` | Same source/sink behavior and both configured alternate settings |
| `loopback`, `soak` | Exact byte echo on the selected bulk pair |

Generic mode never sends CST1 vendor controls. It reports host byte accounting,
not device counters. IN and OUT must have equal bulk maximum packet sizes.
Loopback is packet-chunked to accommodate finite-buffer firmware. Source reads
are rounded to packet boundaries. Descriptors are read without changing the
alternate setting; data tests select the configured active alternate.

Generic mode does not automatically switch device behavior: source/sink and
loopback are mutually exclusive declarations. A combined test selection that
requires both is rejected. Use separate device configurations/runs instead.

### CST1

**CST1** is the cooperative protocol implemented by the original stress ROM,
not a USB standard. Any device implementing this contract can use the profile.
The lab preset selects VID/PID `0424:0007`; change those IDs for another device.
No MCU checkout is required, but compatible firmware must already be installed.

CST1 fixes configuration 1, interface 0, empty alternate 0 and bulk alternate 1,
OUT `01` and IN `81`. EP0 is 64 bytes; bulk packets are FS 64 or HS 512.
Capability response `CST1`, version 1, and required feature bits are checked
before data traffic; ordinary OCP recovery devices are rejected.

All generic test names plus:

| Test | Purpose |
|---|---|
| `control` | Seeded zero/short/multi-packet vendor control write/read-back |
| `chapter9` | CST1-specific configured-state descriptor/status/alternate subset and negative STALL recovery |
| `queued_control` | Multiple outstanding EP0 read-back requests |
| `cancel` | NAK-blocked single/queued IN and OUT cancellation, counters, and recovery after pipe reinitialization |
| `port_cycle` | Native Windows `UsbK_ResetDevice`, cleared firmware marker, and new control/loopback traffic |
| `iso_loopback` | HTG-only isolated ISO EP1 OUT/IN: one 512-byte packet, EP0 echo-readiness handshake, per-packet status and exact payload validation |
| `length_randomization` | Bulk loopback with ZLP, packet-boundary and seeded random workload lengths through four packets; exact payload and byte/packet accounting |
| `interrupt_registers` | Quiesced data-endpoint INTSETSTAT/INTSTAT set/read/clear checks, followed by four observed interrupt-on-NAK reset events and exact interrupt echoes |
| `frame_numbers` | Live device frame-number observations: require bits 10:5 both zero and one, progression and at least one wrap |

The CST1 `chapter9` test reads the full configuration using `wTotalLength`,
checks every advertised bulk/interrupt/ISO alternate, and validates every
other-speed endpoint. Legacy two-alternate firmware remains supported.

`frame_numbers` requires firmware capability bit 7 and explicit GUI/CLI
selection. It samples the device INFO frame field for the configured Soak
seconds (minimum 2.2 seconds). A frozen counter, missing upper bits, malformed
response or missing wrap is a failure. It does not inject arbitrary SOFs or
qualify SOF timing compliance.

`interrupt_registers` requires firmware capability bit 6 and explicit GUI/CLI
selection (excluded from Select compatible tests). Alternate 0 masks endpoint
interrupt delivery while testing each supported data-endpoint status bit.
Pending events cause failure without overwriting them. EP0, frame and device
status bits are deliberately excluded during the live control transaction.
The previous interrupt-enable mask is restored. Interrupt endpoint selection
and halt/clear then exercise both non-control NAK directions; bulk is restored
even on a host-side test failure. Control-endpoint NAK enables are not covered.

`length_randomization` is available as a CST1 GUI checkbox or CLI test. It uses
the selected seed and iteration count, with 16 random workloads per iteration
in addition to mandatory boundaries. It does not claim larger ISO,
high-bandwidth or OCP recovery-arbiter coverage.

`iso_loopback` is an explicit GUI/CLI selection and is not included by
**Select compatible tests**. It always sends one packet per direction,
independent of the other workload size/iteration settings. It requires new
firmware advertising ISO capability bit 5, High Speed, and the additional
EP1 ISO alternate; older firmware fails explicitly before any ISO submission.
It uses the native asynchronous ISO API, not bulk/interrupt calls. No failed
ISO packet is retried and no IN request is submitted unless MCU echo readiness
is confirmed through EP0. Continuous streaming and high-bandwidth ISO are not
covered. An ISO-capable OS/libusb driver is required; unsupported backends
are reported as failures rather than silently using another transfer type.
On the current HTG setup, ISO loopback passed through Linux/libusb over WSL
USB/IP. Native Windows with the installed libusbK 3.1 driver reported
"Incorrect function" for ISO OUT; that path is not yet validated. No driver
is changed automatically. To use the Linux GUI, attach the target to WSL and
run `python3 usb_stress_gui.py` with Tkinter/WSLg available. The Windows GUI entry is selectable. Subsequent FPGA tests passed with WinUSB
on both devices; the libusbK ISO path remains unvalidated.

```shell
python usb_stress.py --profile cst1 --vendor-id 0x0424 --product-id 0x0007 \
  --tests iso_loopback --seed 19 --timeout-ms 5000 --report iso-loopback.json
```

Without `--tests`, CST1 runs the original seven groups:
`control,bulk,loopback,halt,alternate,duplex,soak`.

Run expanded coverage explicitly:

```sh
python usb_stress.py --profile cst1 --vendor-id 0x0424 --product-id 0x0007 \
  --tests control,bulk,loopback,halt,alternate,duplex,soak,chapter9,queued_bulk,queued_control,cancel,port_cycle \
  --iterations 2 --queue-depth 8 --duration 10
```

Omit `port_cycle` on Linux or with WinUSB. A serial selector disambiguates normal
tests, but the native port-cycle API selects by VID/PID only: this test requires
exactly one matching device even when a serial is supplied.

Protocol (device-recipient vendor requests):

| Request | Meaning |
|---|---|
| `40/5b` | Write up to 1024 control-test bytes |
| `c0/5c` | Read last completed control write |
| `c0/5d` | 16-byte capability block, `<4sBBBBHHI` |
| `40/5e`, value 0/1 | Source/sink or loopback; reset counters/queues |
| `c0/5f` | Four LE u32s: OUT/IN bytes and OUT/IN packets |

Counters wrap modulo 2^32. The capability block contains magic, version, mode,
alternate, speed (1 FS / 2 HS), packet size, control maximum, and feature bitmap.

## Coverage limits

- Real asynchronous transfers use `libusb1`/`usb1`, not simulated queueing with
  synchronous worker threads. `--queue-depth` is 2..64 per bulk direction/EP0.
- Whole-queue cancellation is supported; selective unlink from a continuing
  queue is not. Cancellation recovery includes alternate/mode pipe reset.
- Port cycling is not an isolated bus-reset test, MCU reboot, or verified VBUS
  power cycle. Standard PyUSB `reset()` is not used as a substitute.
- Linux kernel scatter-gather/DMA mapping, continuous ISO streaming,
  high-bandwidth ISO, controlled suspend and remote wakeup are not implemented.
  CST1 supports advertised interrupt endpoints and isolated 512-byte ISO.
- Windows may intercept/rewrite standard requests. `chapter9` is not USB3CV
  compliance coverage.
- Async batches include handle/alternate setup; throughput is not line-rate
  or a persistent-queue benchmark.
- USB devices are not reset/retried automatically after a test failure.

## Offline development checks

```sh
python -m unittest discover -s tests -v
```

Tests use fake USB transports and owned-process mocks; they do not access USB.
Tkinter widget tests need a desktop and are explicitly skipped when unavailable.
The extracted CST1 engine was previously exercised on HTG-940, but the new
standalone/generic application has **not** been hardware-qualified.

Licensed under Apache-2.0. The initial CST1 host engine was extracted from
[caliptra-mcu-sw](https://github.com/chipsalliance/caliptra-mcu-sw); the existing
MCU repository scripts remain independent and unchanged.

## Coordinated dual-device CST1 tests (HTG-940)

The existing CLI and GUI expose 13 opt-in dual-device tests through the
shared settings, runner and JSON report format. The implementation is in
`usb_stress_dual.py`; no separate launcher is needed. This update changes only
host-side Python code, not RTL, FPGA bitstreams, ROM or MCU firmware. Compatible
firmware must already be installed.

Both `0424:0007` (MCU0) and `0424:0008` (MCU1) must be in CST1 stress mode;
use libusbK on Windows for non-ISO tests and WinUSB for the isolated ISO test.
Select CST1 and either PID in the GUI, clear single-device selections, then select
only dual tests. The existing runner launches the same CLI and renders its JSON
progress and report. Dual and single-device tests are deliberately separate runs.
The duration field controls dual soak; frame sampling is fixed at 5 seconds and
repeated ISO uses 10 repetitions per device, independently of `--iterations`.
The prototype's `--frame-duration` and `--iso-repeats` options are not exposed
by the integrated CLI. Dual tests use both fixed PIDs, not the GUI's
single-device serial/bus/address selectors. Connect only one DUT pair.

| Test | Purpose |
|---|---|
| `dual_queued_bulk` | Run queued bulk workloads on both devices |
| `dual_queued_control` | Run queued control workloads on both devices |
| `dual_mixed_traffic` | Run control on one device and bulk on the other, then swap roles |
| `dual_cancel_traffic` | Run cancellation on one device alongside bulk on the other, then swap roles |
| `dual_endpoint_matrix` | Exercise coordinated pairs of advertised endpoint profiles |
| `dual_halt_clear_sweep` | Exercise halt/clear checks across eligible profiles on both devices |
| `bulk_multipacket_randomization` | Exercise boundary and seeded random bulk lengths on both devices |
| `control_length_randomization` | Exercise boundary and seeded random control lengths on both devices |
| `interrupt_length_randomization` | Exercise varied lengths across advertised interrupt profiles on both devices |
| `iso_repeated_loopback` | Repeat the existing isolated ISO loopback on both devices |
| `dual_interrupt_registers` | Run the existing interrupt-register checks on both devices |
| `dual_frame_numbers` | Run the existing frame-number checks on both devices |
| `dual_soak` | Run timed loopback workloads on both devices |

Test identifiers remain stable for saved settings and report consumers.
The four identifiers without a `dual_` prefix also open both devices.
**Select compatible tests** does not select any of these opt-in cases.

### Non-ISO run

```powershell
py -3.12 -u .\usb_stress.py --profile cst1 --vendor-id 0x0424 --product-id 0x0007 --tests dual_queued_bulk,dual_queued_control,dual_mixed_traffic,dual_cancel_traffic,dual_endpoint_matrix,dual_halt_clear_sweep,bulk_multipacket_randomization,control_length_randomization,interrupt_length_randomization,dual_interrupt_registers,dual_frame_numbers,dual_soak --iterations 1 --duration 300 --queue-depth 8 --timeout-ms 5000 --report dual_results.json
```

With WinUSB on both devices, run separately:

```powershell
py -3.12 -u .\usb_stress.py --profile cst1 --vendor-id 0x0424 --product-id 0x0007 --tests iso_repeated_loopback --report dual_iso.json
```

Each case opens both devices, runs coordinated workers, reports per-device
results and host workload overlap, and closes both handles. Failures do not stop
subsequent cases. Host overlap does not prove bus-level arbitration. Endpoint
pairings are derived from advertised profiles, not simultaneous activation of all
physical endpoints. Bulk multi-packet checks use source/sink accounting, not
multi-packet echo. ISO remains isolated 512-byte transfers, not streaming or HBW.
Explicit toggle/skip, async wakeup, DMA base sweep, address assignment, HIRD,
chirp failures and OCP-specific length coverage remain outside this extension.
GUI stop may force termination while workers are in blocking USB calls or soak;
cleanup and report completion are then not guaranteed.

### Running all tests from PowerShell (dual MCU)

Run from the repository directory after recovery, with the recovery GUI closed
and no other stress processes running. Install dependencies if needed:

```powershell
py -3.12 -m pip install -r requirements.txt
```

Use libusbK for both devices (0424:0007 and 0424:0008). The following script
runs 17 single-device cases per device and 12 dual-device cases (46 case invocations).
Single-device cases run independently and sequentially to isolate port resets;
dual-device cases coordinate both devices. Each case has its own JSON report and
live console log. A nonzero exit code is recorded and does not stop the script.
The three soak stages each run for 180 seconds (nine minutes total soak time,
plus other test and setup time). Single-device and dual-device frame sampling is five
seconds. ISO is excluded and documented separately below. This longer regression uses
180-second soak stages; the preceding non-ISO example uses a 300-second soak.

```powershell
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$dir = New-Item -ItemType Directory -Force -Path "results\All_$stamp"
$singleTests = 'descriptors,control,bulk,loopback,halt,alternate,duplex,chapter9,queued_bulk,queued_control,cancel,endpoint_sweep,length_randomization,interrupt_registers,frame_numbers,port_cycle,soak'.Split(',')
$dualTests = 'dual_queued_bulk,dual_queued_control,dual_mixed_traffic,dual_cancel_traffic,dual_endpoint_matrix,dual_halt_clear_sweep,bulk_multipacket_randomization,control_length_randomization,interrupt_length_randomization,dual_interrupt_registers,dual_frame_numbers,dual_soak'.Split(',')
function Invoke-StressCase($label, $usbPid, $test, $seconds) {
    $base = Join-Path $dir.FullName "${label}_${test}"
    Write-Host "`n========== $label : $test =========="
    py -3.12 -u .\usb_stress.py --profile cst1 --vendor-id 0x0424 --product-id $usbPid --tests $test --iterations 1 --duration $seconds --queue-depth 8 --timeout-ms 5000 --sweep-pairing any --sweep-traffic all --report "$base.json" 2>&1 | Tee-Object -FilePath "$base.log"
    $rc = $LASTEXITCODE
    Write-Host "RESULT: $label $test exit=$rc"
    Add-Content -Path (Join-Path $dir.FullName 'summary.csv') -Value "$label,$test,$rc"
}
Set-Content -Path (Join-Path $dir.FullName 'summary.csv') -Value 'device,test,exit_code'
foreach ($mcu in 0,1) {
    $usbPid = if ($mcu -eq 0) { '0x0007' } else { '0x0008' }
    foreach ($test in $singleTests) {
        $seconds = if ($test -eq 'soak') { 180 } else { 5 }
        Invoke-StressCase "MCU$mcu" $usbPid $test $seconds
    }
}
foreach ($test in $dualTests) {
    $seconds = if ($test -eq 'dual_soak') { 180 } else { 5 }
    Invoke-StressCase 'Dual' '0x0007' $test $seconds
}
```

An exit code of zero indicates success; inspect the JSON for per-device details.
If a reset disrupts the other device, restore stress mode before continuing or
rerun affected cases. This script does not automatically perform recovery.

### Running single-device tests only

Use the script above without the final `foreach ($test in $dualTests)` loop.
For one single-device test on MCU1, for example:

```powershell
py -3.12 -u .\usb_stress.py --profile cst1 --vendor-id 0x0424 --product-id 0x0008 --tests soak --duration 180 --report mcu1_soak.json
```

### Running dual-device tests only

Use the non-ISO command above, or omit the single-device MCU loop from the
full script. The PID argument is a CLI selector; dual-device cases open both
fixed device PIDs. Do not mix single-device and dual-device names in
one CLI invocation. For a quick smoke test:

```powershell
py -3.12 -u .\usb_stress.py --profile cst1 --vendor-id 0x0424 --product-id 0x0007 --tests dual_queued_bulk,dual_queued_control,dual_mixed_traffic --iterations 1 --timeout-ms 5000 --report dual_quick.json
```

### Running ISO tests with WinUSB

Stop all stress processes and bind only the two target devices to WinUSB (not
the hub or host controller). Confirm both are in stress mode. Run the single-device
ISO case for each device and the repeated dual-device case separately:

```powershell
foreach ($usbPid in '0x0007','0x0008') {
    py -3.12 -u .\usb_stress.py --profile cst1 --vendor-id 0x0424 --product-id $usbPid --tests iso_loopback --report "iso_$usbPid.json"
}
py -3.12 -u .\usb_stress.py --profile cst1 --vendor-id 0x0424 --product-id 0x0007 --tests iso_repeated_loopback --report dual_iso.json
```

The single-device case transfers one 512-byte packet per direction; the dual-device
case repeats it ten times per device. Restore libusbK before non-ISO regression.

### Coverage scope and validation status

These are implemented host-side scenarios, not measured RTL coverage or a
completed FPGA regression. Endpoint-pair counts depend on the profiles advertised
by the installed firmware; a fixed count is not guaranteed.

| Coverage item | Added scenarios | Scope |
|---|---|---|
| #2 - Dual-device concurrent EP | Queued bulk, queued control, mixed traffic, cancellation and soak | Partial; reports host workload overlap |
| #3 - EP index sweep, both devices | Coordinated profile pairings and halt/clear sweeps | Partial; advertised profiles, not all endpoints active at once |
| #5 - Transfer length randomization | Bulk, control and interrupt lengths; repeated ISO loopback | Partial; existing firmware capabilities apply |
| #9 - Device interrupt status RW | Existing interrupt-register checks on both devices | Partial; not an unrestricted register-access sweep |
| #10 - Frame number checks | Existing frame-number verification on both devices, including bits 10:5 | Observation only; no frame-number randomization or SOF injection |

The standalone prototype's `dual_queued_bulk`, `dual_queued_control` and
`dual_mixed_traffic` were reported to pass on FPGA. That result does not qualify
this integrated CLI/GUI package. All integrated scenarios, GUI execution and
driver-specific behavior remain pending hardware validation.
