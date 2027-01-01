# J314s ten-CPU boot arguments

An offline lab overlay for a private copy of
[pdsf_boot.c](../m1-native-boot/b1/src/pdsf_boot.c). The release stage reads
`cpus=` with the M1's limit of eight and uses the last one if there are
several. This gives T6000 its own check with a limit of ten. It contacts no
device and enables no chip.

[overlay.py](overlay.py) inserts [cpuargs.inc](cpuargs.inc) and calls it for
T6000 only. It stops unless the release T8103 check is present, unchanged and
ahead of the call, and unless the [strict hold](../j314s-hold/README.md) is
already applied: the release hold routine cannot hold CPUs 8 and 9. T8103
keeps the release check, including its use of the last `cpus=`.

## Rules for T6000

- Exactly one `cpus=`, written as plain decimal 1 to 10. Leading zeros, signs,
  hexadecimal, suffixes and a missing value are refused.
- Exactly one `sfcpuheld=1` for two or more CPUs, and none for one CPU.
- No `cpumask`. XNU panics when it is combined with `cpus=`.

The first two are the rules of the offline
[schema](../t6000-stage/aura-schema.c). This check also counts an argument
without `=`, because XNU reads a bare `cpus` as a setting.

## Run

From this directory, on AArch64 Linux:

```sh
out=$(nix-build --no-out-link --option substitute false)
cat "$out/tests.txt"
```

The build links two complete Aura stage 2 images, one from the release source
and one with both overlays, and discards them. The tests then run:

- the check itself under ASan and UBSan, against a Python model, the schema
  and XNU's own boot argument functions cut from the pinned source;
- each stage's ARM64 `pdsf_boot_records` under QEMU user mode. Every T6000
  case is refused by the chip check. The release and overlaid stages print the
  same messages for every T8103 case;
- the T6000 code in the overlaid object. The object is not altered: the
  harness passes the chip check as T8103 and changes the chip number after it.

## Limits

- The stage still refuses T6000. This does not change that check.
- The stage tests stop at an invalid kernel record, right after the CPU
  arguments. The hold is linked here but tested in its own directory.
- `cpus=2` to `cpus=9` still hold all nine secondaries, as on T8103. XNU then
  leaves the rest in the hold page. That is not tested.
- The loader checks only the syntax. The core inventory is checked by the hold.
- No tree outside this build is changed, so the release stage and its image
  still accept at most eight CPUs. A pass is not evidence of a J314s boot.
