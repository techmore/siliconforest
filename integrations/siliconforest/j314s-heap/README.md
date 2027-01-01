# Aura heap and J314s payload placement

This offline test runs the signed file reader with Aura's allocator, file
system code, decompressor and ARM64 loader objects. It compares a
[J314s development stage](../j314s-loader/README.md) with a private copy
that reserves space for the heap before loading
the file and validates the [finished device tree](../j314s-adt-transfer/README.md)
before any secondary CPU hold. Neither image is installed or retained.

## Reproduce

Run on AArch64 Linux. The default build uses disposable synthetic fixtures
and runs one test process at a time to bound memory use.

```sh
out=$(nix-build --no-out-link --option substitute false --max-jobs 1 --cores 4)
cat "$out/tests.txt"
```

For a local kernel collection and RAM disk, supply the pinned Aura signer
and the exact pair verified by [replay](../j314s-replay/README.md).
Use Python, Nix, mtools, mkfs.fat and sfdisk with 4 KiB sector support.

```sh
ulimit -c 0
python3 -B lab.py "$aura/tools/secboot_sign.py" "$kc/kernel" "$results/compact.ext4"
```

Compare the collection and root hashes to the replay report. The script
signs the supplied bytes with a fresh key. This tests transport integrity
and does not authenticate their origin. Only the public key goes into Nix.

The local run packs the same kernel and RAM disk twice. The default payload
uses `cpus=10 sfcpuheld=1`. A separately signed payload uses `cpus=1` and is
reported under `single_core`. The harness checks the command line and CPU
nodes in the actual placed bytes. Single-core placement requires exactly
`cpu0` and zero secondary hold calls. The normal ten-core path expects all
ten nodes and nine simulated holds.

The synthetic tests also move the running flag from CPU 0 to CPU 9. The
build without the transfer check accepts the inconsistency. The combined build must report
`CPU_STATE` before sending a hold call.

## Scope

The [overlay](overlay.py) moves the heap past reserved firmware ranges,
rejects overlaps it discovers after startup, and bounds allocations for
the file, inflated collection and EL2 page. It allows 8 MiB for temporary
buffers. Actual firmware allocations may differ. Rejecting an overlap
cannot undo any earlier writes by Aura.

The harness uses a simulated NVMe controller, synthetic firmware and a Linux
process under QEMU. Each case uses one fixed chip ID. Both builds require
T6000 and a J314s firmware tree before storage access. The negative cases
check that a different chip or board causes zero controller commands and
zero CPU holds. The internal harness label `booted` means the loader
selected a next stage and placed its arguments. The harness **never jumps
to the kernel**. CPU startup, watchdog reset, cache behaviour and the real
machine's free heap are outside this test.

## Compact payload observations

The 30,032,736-byte signed file from the queries collection and 80 MiB root
fit in both the contiguous and fragmented cases. The roomy case used
54,010,094 bytes of additional heap between startup and layout. At the
smallest successful RAM size in that fixture no space remained above the
placed image. Taking away another 16 KiB produced `NO_ROOM`. This is a
placement boundary, not a minimum RAM recommendation for XNU.

In the emulator layout with the panel at 192 MiB and no extra startup
allocations, the path without heap protection changed 23,664,580 bytes of protected
fixture data. The modified path left all monitored ranges intact.
The test includes an already-overlapping startup case to distinguish
rejection from prevention. Real iBoot addresses remain unknown.
