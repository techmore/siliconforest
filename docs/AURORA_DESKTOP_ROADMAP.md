# A usable SiliconForest desktop on Aurora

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
