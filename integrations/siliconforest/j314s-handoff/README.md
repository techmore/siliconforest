# J314s firmware handoff

Offline build and test of the step that decides where XNU goes on a T6000
and which Boot_Video it gets. Both come from the boot arguments and Apple
device tree the firmware passed, not from the emulator fixture's addresses.
No chip is enabled, and the output has no bootable image. No native boot
has been attempted.

```sh
out=$(nix-build --no-out-link)
cat "$out/tests.txt" "$out/gate.txt" "$out/combined.txt"
```

The build adds [handoff.c](handoff.c) and [its call sites](stage.py) alongside the
[strict secondary hold](../j314s-hold/README.md) and
[ten-core parser](../j314s-cpuargs/README.md) in a private copy of the
loader. It links a complete Aura stage 2 from the same pinned revision as the
[stage link check](../t6000-stage/README.md). It checks that the loader calls
the handoff and CPU hold routines in the same binary. The disassembly is
saved in `calls.txt`. The handoff object may import only the tree parser, the layout
routine and string functions. The image is then discarded. The unchanged
T8103 check still comes first. `gate` runs the patched loader object with
chip 0x6000 and requires that refusal.

[test_combined.py](test_combined.py) runs the same loader object with
valid and malformed CPU arguments. A simulated T6000 must always stop
at the chip check. To exercise parsing separately, the QEMU harness changes
the simulated chip ID after that check and supplies a deliberately invalid
kernel. Valid arguments reach kernel validation. No CPU is started.

## Rules

- **Memory bounds.** As in the [diagnostic](../t6000-stage/README.md),
  the lab accepts up to 32 GiB of DRAM starting at 1 TiB. Usable memory
  may start higher. The tree must fit within 4 MiB and its virtual range
  must not wrap.
- **Framebuffer.** Boot_Video must be the 3024 × 1964, 30-bit panel, start
  exactly at `/vram`, and fit in it. Only the display mode is changed. The
  finished boot arguments are compared with the firmware's record again.
- **Firmware ranges.** Collected from `/chosen/memory-map`,
  `/chosen/carveout-memory-map`, `/vram`, `/pram`, `/socd-trace-ram`, every
  `segment-ranges` and the region properties of `/arm-io` devices and their
  nubs, the tree itself, and the memory controller windows Aura found.
- **Placement.** XNU treats everything from its base to the end of RAM as its
  own, so the base goes above every firmware range below that end. If that
  leaves too little room, the boot is refused. Memory is never trimmed.
- **Refusals.** A missing, duplicate, wrapped, unfilled or wrongly sized entry
  refuses the boot with a fixed label. The seven carveouts Aura needs on T600x
  and a display coprocessor segment are mandatory.

`region-id-24` is treated as usable RAM, as Aura does on T8103 and T8142. That
meaning is not confirmed for T6000. If present, it must contain all of XNU's
memory.

## Tests

`test_handoff.py` generates random synthetic handoffs and compares the result
with a separate Python model. Each case runs the stage's ARM64 objects under
QEMU user mode and the same source under ASan and UBSan. Damaged trees run
under the sanitizers only.

To rehearse with the ranges of a J314s running Linux, read-only and without
printing addresses (needs Python 3.11 or newer):

```sh
python3 -B test_handoff.py --probe "$out" --linux-dt /sys/firmware/devicetree/base \
  --collection /path/to/kernel --ramdisk /path/to/root.ext4
```

This rebuilds an approximate handoff from the tree Aura made for Linux. The
output lists the values Linux does not expose and the test substitutes. It is
not the firmware's own record and does not show that a native boot would work.

## Before native use

1. Run `j314s_read` on the original boot arguments and Apple tree of one
   boot. Aurora's public trees have zeroes where iBoot fills in addresses, so
   the mandatory entries and `region-id-24` are unconfirmed on this machine.
2. Validate the [stop-only diagnostic](../t6000-stage/README.md) against
   the same boot. It now accepts an offset usable base within its 32 GiB
   lab limit and checks the range against the Apple tree.
3. The release loader still has the T8103 restriction and eight-CPU limit.
   Payload transport also needs hardware validation. See the [stage notes](../t6000-stage/README.md).
4. [Early XNU maps and draws on the framebuffer](../j314s-fbmap/README.md)
   in synthetic layouts above usable RAM. Physical output remains untested.
