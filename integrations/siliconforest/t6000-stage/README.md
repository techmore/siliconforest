# J314s stage 2 diagnostic

This opt-in build stops after checking the Apple device tree. It is for
offline inspection. It does not change the release image, installer or
machine eligibility. No native execution has been demonstrated.

```sh
cd integrations/siliconforest/t6000-stage
CC=clang python3 -B test_stage.py -v
out=$(nix-build --no-out-link)
python3 -B verify.py "$out"
```

The Nix override inherits the [release stage 2](../../../release/boot-stages.nix)
source, patches and post-patch setup. It uses the pinned omacom/m1n1
121fcbf35d4501814b58ca5347926a4173b6a512 raw linker, entry convention,
boot argument structure, string routines and Makefile. Its complete object
list is entry.o, diagnostic.o and string.o. The diagnostic includes the
release [bounded tree parser](../m1-native-boot/b1/src/pdsf.c) and drops
unreferenced code at link time. It has no normal startup, storage, payload
reader, device initialization, secondary CPU start, watchdog access,
relocation support or XNU handoff. The watchdog may still be running.

The ELF and raw diagnostic use a private stack. Entry assumes the same
trusted, accessible boot_args pointer provided to m1n1. The C stage checks
the boot argument revision, expected physical base and ADT range before
parsing up to 4 MiB. It records a fixed status in its own RAM at j314_log
and waits indefinitely on both match and rejection. There is no console
or persistent log. The linker check enforces the entry offset, empty runtime
relocation and GOT ranges, linked function list and terminal loops.
The disassembly omits the linker script's padded empty relocation section.
No boot.bin or installer artifact is produced.

The [J314s metadata tests](../j314s-aic/test_aurora_adt.py) document the
Aurora restore trees and live Apple properties behind the layout checks.
The parser checks exact target and SoC strings, one translated AIC range,
the 64-bit event offset, UART range and interrupt, first watchdog range,
and CPU IDs and clusters. Device register addresses are compared as numbers
only. The Linux split AIC layout cannot substitute for this Apple layout.

For a separately authorized Apple ADT stream, compile the same parser as an
unprivileged host tool. It reads standard input only and emits a fixed label.
A match returns 0 and a rejection returns 77. The host path does not exercise
the assembly, boot argument translation or memory log.

```sh
clang -std=c11 -O2 -DPDSF_HOST -ffunction-sections -fdata-sections -Wl,--gc-sections \
  -I../m1-native-boot/b1/src diagnostic.c -o /tmp/sf-j314-stage-check
```

## Aurora installer build

The optional Aura build uses the [installer submodule revision](https://github.com/aurora-silicon/aura/tree/11f47bfdc777da4dbbc44524ffe83883099c4c5e)
for its boot argument layout, chainload header, linker, Makefile and string routines.
It compiles the same SiliconForest diagnostic and ADT parser as the m1n1 build.

```sh
out=$(nix-build aura.nix --no-out-link)
python3 -B ../t6000-emulation/run.py "$out"
```

The raw Aura diagnostic spans 192 KiB including its stack. Its packed
relocation section must be empty. Both builds passed the matching tree,
wrong board, truncated tree and invalid pointer cases using synthetic
inputs under QEMU. This does not run Aura startup, display initialization,
storage or the kernel. It is deliberately absent from the install catalog.

## Linking the SiliconForest loader with Aura

Run `nix-build aura-loader.nix --no-out-link` here for a relocatable
ARM64 object and its dependency lists. Run `nix-build aura-link.nix --no-out-link`
for the complete ESP stage-two ELF link check. The second build retains
pdsf_boot through the linker, checks the assembled EL2 page digest and
uses the real SEP entropy routine and Rust ESP logging implementation.
The result contains symbol and size reports only. The test had zero
undefined symbols. It does not invoke pdsf_boot at startup.

The hold adapter checks Aura's active callback, all four arguments and the
EL2 acknowledgement before clearing a dispatch. The separate
[shared CPU experiment](../t6000-smp/README.md) exercises the resident page,
not real reset registers. The original T8103 gate is intact. This link test
does not establish T6000 eligibility or provide installable boot files.

### Offline Aura hold validation

The adapter derives the acknowledgement address and tag independently of
the recorded dispatch. It accepts only a 16 KiB aligned resident page in
the loader's RVBAR address range, entry at offset 8, and the secondary's
own slot. A matching pair of incorrect dispatch and caller arguments
cannot redirect the acknowledgement read to a different secondary.

```sh
b=../m1-native-boot/b1/src
tmp=$(mktemp -d)
cc -std=c11 -O2 -DPDSF_HOST -I"$b" test_aura_hold.c "$b/pdsf.c" -o "$tmp/hold"
"$tmp/hold"
rm "$tmp/hold"
rmdir "$tmp"
```

The host test uses synthetic memory and records reads. It checks all nine
J314s secondary slots, the J293 boundary, malformed pages, stale and
cross-CPU acknowledgements, and double retirement. It cannot verify CPU
ordering or hardware state. The real loader still restricts startup to
T8103 and its eight-slot plan.

### ARM64 Aura loader and graphics collection

Run this from this directory on AArch64 Linux with a matching kernel,
IOGraphicsFamily fileset and early-boot JSON from
[the QEMU harness](../t6000-loader/README.md). Set `j` to the lab artifact
directory. No kernel build or device is required.

```sh
j=../../../../results/j314s
probe=$(nix-build aura-handoff.nix --no-out-link)
python3 -B test_aura_handoff.py "$probe" \
  "$j/lab/System/Library/Kernels/kernel.development.t6000" \
  "$j/graphics/kernel" "$j/graphics-early-boot.json"
```

The user-mode QEMU test links the actual Aura ARM64 loader.o from
aura-loader.nix. Section garbage collection removes startup, EL2 and SMP
functions. The test verifies the mapped bytes against an independent
Mach-O model and compares every layout field, physical entry and boot
argument pointer against the matching trace. It rejects missing graphics,
incorrect input digests and mismatched addresses. Firmware, ADT and RAM
root sizes are fixture reservations. No payload is executed.

An offline match leaves two independent restrictions in pdsf_boot.c.
Startup accepts only T8103. The J293 eight-CPU parser rejects the ten-CPU
request accepted by the J314s parser. The test verifies both restrictions
remain in place and checks that rd=md0 fails without a RAM root record.

### Offline CPU profiles

The ARM64 loader object includes an offline planner for J314s/T6000
(ten CPUs, inventory mask 0x3ff) and J293/T8103 (eight CPUs, 0xff).
The board and chip must agree with the full inventory. The command line
selects a requested count within that capacity. For this rehearsal it must
include one explicit cpus= value and, for SMP only, one sfcpuheld=1 token.
Every present secondary gets a slot for SMP, even if XNU requests fewer
cores. The planner rejects conflicting directives without changing the
previous output. Inventory masks are test inputs, not observations of
live cores.

The profile test runs during the handoff build and can be repeated without
a collection.

```sh
probe=$(nix-build aura-handoff.nix --no-out-link)
"$probe/bin/qemu-aarch64" -cpu max "$probe/bin/test" --cpu-profiles
```

The planner has no path to start CPUs. The production CPU parser and chip
guard remain unchanged. The separate full Aura link test still uses the
original startup path.
