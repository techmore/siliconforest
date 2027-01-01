# J314s CPU branch to the launchd denial

An offline trace that boots the matched T6000 pair as an M1 Pro core, with
uart0 modeled, until the kernel refuses `/sbin/launchd`. QEMU TCG only. It
contacts no device and builds nothing bootable.

[j314s-el2](../j314s-el2/README.md) found that the
[t6000-loader](../t6000-loader/README.md) harness stops at XNU's first UART
poll once MIDR names a J314s core. All earlier launchd traces used QEMU's own
MIDR, which skips that code. This is a separate variant. The other harnesses
are unchanged, and their checks and observers are reused.

## What differs from j314s-replay's trace

- **CPU identity.** MIDR is 0x612f0240, core 0 of a real J314s as recorded in
  [t6000-console](../t6000-console/README.md).
- **CPU_OVRD.** The three values are the ones a j314s-el2 report shows at the
  kernel entry after the loader's EL2 page: 0, 0xa00000 and 0xf00000. The older
  0x2a00000 cannot occur there. The report must be for the same pair.
- **uart0.** [monitor.S](monitor.S) emulates each access to 0x39b200000 at EL2
  and includes the existing register monitor for everything else. It has a
  16-byte transmit FIFO that drains one byte per four status reads. Any access
  that is not a modeled 32-bit register stops the guest: receive, interrupt
  enables, overruns, other sizes and other pages.

The kernel, collection and root are the files `queries-replay/summary.json`
names, hashed before and after. No instruction or guest register is changed by
the debugger, and no provider is substituted.

## Run

From this directory on AArch64 Linux, set `el2` to the matching
[j314s-el2 report directory](../j314s-el2/README.md). The output directory
must be new.

```sh
r=../../../../results/j314s
mkdir -p "$r/console-trace"
nix-shell --pure ../t6000-loader/shell.nix \
  --run "./run.sh $r \"$el2\" $r/console-trace/NEW"
```

Keep the output private. `trace/trace.json` holds the six recorded boots.

## Results

- With each CPU_OVRD value, XNU prints its 72-byte checkpoint line on uart0,
  mounts md0 read-only and returns LOAD_PROTECT for launchd. Apart from MIDR,
  CPU_OVRD and the console, the record equals `queries-boot.json`. Signing and
  MAC enforcement read 1.
- With uart0 also selected as XNU's console, the kernel logs
  `cpu 0: MIDR part 0x024` and ends with its own missing-provider denial. It
  calls the cluster type "SMP" because it prints that before registering the
  processor.
- A UART that never gets ready costs 2^20 polls and the line. The boot still
  reaches the same denial.
- Without the model, the stall is the one j314s-el2 recorded, at 0x39b200010
  with the same syndrome and PC. With QEMU's own MIDR there is no UART access.

## Limits

- **The denial is still the expected negative result.** No userspace runs, and
  no AMFI provider exists.
- The entry is the emulator's, not the loader's EL2 page. Only the page's
  CPU_OVRD values are used. Its HCR_EL2 and other state are not.
- Only the identity is an M1 Pro's. Feature registers, caches and instructions
  are those of QEMU's `max`, and one core runs. Counters are the bounded model
  from t6000-loader.
- UART time is counted in status reads. Baud rate, pins, clocks, receive and
  interrupts are not modeled. The initial 115200 8N1 setup is an assumption
  about the loader. An access that hangs on hardware would not show here.
- The console runs use a synthetic `serial-device` entry, a 24 MHz clock and
  `serial=3`. Whether a J314s tree selects uart0 is not established.
- The framebuffer variant and the handoff, signature and transport replay were
  not repeated with this MIDR.
- The loader still refuses T6000. This is not evidence of a J314s boot.
