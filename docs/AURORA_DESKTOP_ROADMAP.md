# A usable SiliconForest desktop on Aurora

[M-series desktop references and binary compatibility checkpoints](design/m-series-desktop.md)

This fork follows the [SiliconForest roadmap](https://github.com/chriskearney/siliconforest/issues/23).
Our first milestone is a repeatable work session on ARM64 Linux. Keep Aurora
available for daily work while testing SiliconForest in a separate VM.

## How we choose work

For each five tasks, aim for three that unblock a real workflow and two that
improve the shared platform. A reproducible data-loss or sandbox problem
takes priority. Prefer a shared framework fix that helps several applications.
Keep a small regression test for every fix and rerun the affected application
on a disposable disk. Report missing imports separately from runtime behavior.

## First work session

1. **Desktop and input** ([#38](https://github.com/chriskearney/siliconforest/issues/38)).
   Open Terminal, type, select, copy and paste multiline text into a second
   application, switch focus, scroll and resize. Check that paste happens
   exactly once. Record cold boot and time to first usable input.
2. **Browser** ([#56](https://github.com/chriskearney/siliconforest/issues/56)).
   Launch unmodified Firefox with its sandbox enabled. Verify an offline page
   paints, then test DNS and certificate-verified HTTPS, navigation, typing
   and clipboard. Check public documentation, GitHub and the ChatGPT sign-in
   page without credentials. Record failed requests and rendering separately.
3. **Work and persistence**. Edit a scratch file, run a command, save a browser
   bookmark, shut down cleanly and reopen both in the same persistent session.
   Repeat after a second restart. Preserve the base image for reproducibility.
4. **Media** ([#32](https://github.com/chriskearney/siliconforest/issues/32)).
   Check stereo sample integrity, then opt-in playback. Play a short video and
   record dropped frames and audio drift before trying YouTube.
5. **Native applications**. Test Brave, Signal, T3 Code, Claude and ChatGPT
   individually. Record launch, visible window, input, save/reopen and clean
   exit. Keep real accounts out until sandboxing and credential storage are
   verified. Use browser access in parallel where available.

## Platform work in parallel

- Compare TCG and KVM on the same image and workflow. Keep a known working
  launcher while experimenting with acceleration.
- Track [write stalls](https://github.com/chriskearney/siliconforest/issues/59)
  and [metadata integrity](https://github.com/chriskearney/siliconforest/issues/61).
  Keep ext4 as the comparison. Check APFS in a disposable data disk through
  guest writes, remount and independent offline verification before root boot.
- Continue the [M1 Pro port](T6000_KERNEL_CONFIG.md) offline. Require hardware
  evidence, reliable recovery and a successful RAM boot before enabling
  installation. Keep the [M4 comparison](M4_MINI_COMPATIBILITY.md) separate.

For each run record the source revision, image identity, accelerator, app
version, elapsed times, results and paths to logs or screenshots. Distinguish
host checks, guest checks and native hardware results. A browser page load
does not establish desktop app support.

## Laptop controls after the first browser session

Keep the main work area clear. Place power, network, Bluetooth and the clock
in a compact top bar, with details and actions available on click. Keep
application launchers separate from these indicators.

- **Power**. Show the laptop battery percentage, charging state and external
  power. Test transitions on AC and battery. Keep mouse battery readings
  separate. Show unavailable data explicitly. Track lid sleep and resume
  independently from display blanking.
- **Network**. Report the VM's Ethernet link and verify name resolution and
  HTTPS independently. On J314s, verify the radio and firmware before enabling
  Wi-Fi scan, join and reconnect. Never infer guest Wi-Fi from host connectivity.
- **Bluetooth**. Verify controller discovery, mouse pairing and reconnect, then
  headset audio. Preserve host input devices during VM tests.

In QEMU, label any host telemetry as host data and keep it read-only. Hide
radio controls without a guest device. Validate driver support separately on
each physical board before calling these controls functional.
