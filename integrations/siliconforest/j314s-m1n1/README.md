# J314s check of the pinned m1n1

Runs T6000 code from the pinned m1n1 in an ordinary Linux process, using the
J314s inventory in Aurora's public restore trees. It contacts no device and
builds no image. From this directory, on AArch64 Linux:

```sh
export SF_ADT_COLLECTION="$HOME/Projects/siliconforest-vm/aurora-adt"
nix-shell --pure --keep SF_ADT_COLLECTION --option substitute false \
  --run 'python3 -B test_m1n1.py -v'
```

The shell takes m1n1 from [sources.lock](../../../sources.lock). Set `SF_M1N1`
inside the shell to test another source tree. `test_pin` then fails on purpose:
review the T6000 changes before updating its revision and hashes.

## What runs

- The complete smp.c with the release stage patches applied to it.
- `hold_secondaries` from [pdsf_boot.c](../m1-native-boot/b1/src/pdsf_boot.c)
  and the real pdsf.c slot arithmetic.
- `mcc_init_t6000` with its constants and structures.

[host.h](host.h) replaces the other m1n1 headers. [harness.c](harness.c) has
register tables in place of MMIO. It starts whichever core the PMGR words
name, so a wrong bit or bank leaves the intended core stopped. The model of a
held core writes the acknowledgement that stub/el2_drop.S would write. The
[QEMU test](../t6000-smp/README.md) runs the real EL2 page.

The release hold routine has room for eight CPUs. A second copy with the
ten-CPU constant is compiled in the temporary directory only. The release
source is unchanged, and the test requires its T8103 guard to come before
decompression, loading and CPU startup.

## Current behaviour recorded by the tests

- Ten J314s cores start and nine are held, in all four restore trees.
- A core that takes the hold call without acknowledging it stays pending.
  The final check in m1n1's main.c then refuses the next stage.
- A core that never starts is only logged. The hold count is eight and the
  caller accepts it, even with `cpus=10`. Compare the count with the inventory
  before any T6000 enablement.
- The stage 2 size patch keeps one EL3 stack because that stage boots T8103
  only. If EL3 were present, no secondary would start and the hold count would
  be zero. That assumption needs review for T6000.

## Limits

The public trees blank each CPU's `state`, so CPU 0 as the boot core is an
assumption. Only the ten-core inventory is covered. Register numbers are
compared with the pinned source and trees, not with hardware. Timing, cache
coherency, wake-up interrupts, reset vector locking and XNU's release of held
cores are not tested. A pass is not evidence of a J314s boot.

## Branch comparison

The [m1-j293 revision](https://github.com/chriskearney/siliconforest-m1n1/commit/121fcbf35d4501814b58ca5347926a4173b6a512)
matches the local pin. Its T6000 memory controller stride and pending-CPU
handoff checks are already present. Type-C display routing on the Linux path
does not establish XNU display support.

- [NVMe timeout handling](https://github.com/chriskearney/siliconforest-m1n1/commit/3b1db8241961f0ca3624b1ca7e675cb4cec6ab9e)
  retains the destination of a timed-out read so a late DMA completion cannot
  write to a reused allocation. This applies to the stage 2 file reader.
- [Display firmware check](https://github.com/chriskearney/siliconforest-m1n1/commit/809541515659bf4e504807fd72bc0a539be5eee7)
  conflicts with this pin. Unknown versions sort as zero and need explicit
  handling before adopting a version comparison.
- [Virtual interrupt controller change](https://github.com/chriskearney/siliconforest-m1n1/commit/7c0df162a1c3b0c2196de80a4979ce91617ae5fa)
  targets a file absent from this pin.
