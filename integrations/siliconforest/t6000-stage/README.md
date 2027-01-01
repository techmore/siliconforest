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
the boot argument revision and allows usable RAM to begin above the 1 TiB
DRAM base. The base and size of usable RAM must be 16 KiB aligned and fit
within a conservative 32 GiB lab limit. This limit is a diagnostic choice.
The translated tree must fit inside usable RAM without address wrap and
must be at most 4 MiB. The parser then checks that /chosen/dram-base is
1 TiB and /chosen/dram-size covers the full usable range. It records a fixed status in its own RAM at j314_log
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
A match returns 0 and a rejection returns 77. By default the host tool checks only
the tree. On a little-endian host, pass `--boot` and prefix the tree with
four little-endian 64-bit values (`phys_base`, `mem_size`, `virt_base`,
`devtree`) to check translation and DRAM bounds. The remaining byte count
supplies the tree size. The tool reads the tree from stdin without accessing
the supplied address. Neither mode exercises assembly or the memory log.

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

### Stop-only Aura startup integration

The optional `aura-startup.nix` build connects the pinned Aura ESP stage 2
to the SiliconForest appended-record parser. It removes the forced
`--undefined=pdsf_boot` retention from the link test. It checks the final
ARM64 disassembly for calls from `run_actions` to `payload_run`, then
through Aura's payload verification and the lab dispatcher to
`pdsf_boot_records` and `pdsf_scan`. The full link must have no unresolved
symbols. Only reports and a Linux user-mode test leave the build directory.

The build enables Aura's audit checks. The new dispatcher requires a
verified payload extent for PDSF, even in audit mode. It also checks RAM
bounds and the incoming top of kernel data. An ordinary non-PDSF header
continues through Aura's own scanner. A recognized PDSF list cannot fall
through to that scanner. The unchanged T8103-only chip check rejects
T6000. An additional unconditional stop immediately after that check
also prevents T8103 from starting the hardware path in this lab copy.
The installed file reader, release build and board eligibility are unchanged.

Run the built-in checks and repeat with a compressed graphics collection.

```sh
set -eu
out=$(nix-build --no-out-link aura-startup.nix)
cat "$out/startup.log"
tmp=$(mktemp -d)
trap 'rm -f "$tmp/records"; rmdir "$tmp"' EXIT
python3 -B ../m1-native-boot/b1/pdsf_pack.py pack \
    --kernel ../../../../results/j314s/graphics/kernel \
    --bootargs='-v cpus=10 sfcpuheld=1' -o "$tmp/records"
"$out/bin/qemu-aarch64" -cpu max "$out/bin/startup-test" "$tmp/records"
```

The QEMU test uses the same dispatcher, boot record and scanner objects
as the full stage, plus Aura's generated packed-log decoder. The test
provides synthetic boot arguments, chip ID and a post-verification byte
extent. It checks missing coverage, one-byte truncation, the chip gate,
the T8103 lab stop, a short memory reservation and non-PDSF fallback.
The 6,834,640-byte record list from the lab graphics collection reached
the T6000 rejection. The test neither verifies a signed envelope nor
executes the full Aura stage. The guard precedes CRC, decompression,
root selection and CPU startup, so the result establishes none of those.

### J314s compressed collection inspection

```sh
j=../../../../results/j314s
probe=$(nix-build aura-j314s.nix --no-out-link)
python3 -B test_aura_j314s.py "$probe" \
  "$j/lab/System/Library/Kernels/kernel.development.t6000" \
  "$j/graphics/kernel" "$j/graphics-early-boot.json"
```

This build inherits the complete stop-only startup check and adds a
Linux ARM64 program invoked with `--j314s-lab`. The inspector first
requires the original dispatcher's T8103-only rejection. It then
examines the same packed bytes in userspace using the stage's PDSF
parser, CRC and gzip objects. No inspection code is linked into Aura.
The lab accepts a plain configuration and a compressed kernel record.
The ten-core inventory is synthetic. The root check must report a missing
root. The layout reserves 384 MiB for a future root and the same firmware
space as the QEMU fixture. These reservations contain no loaded payloads.

The test checks the kernel and collection pairing, compares the decoded
collection byte for byte, and checks its Mach-O bounds, segment count,
all eleven layout fields, entry and boot argument pointer against the
independent fileset model and QEMU trace. A short record list, trailing
bytes, corrupt configuration and kernel checksums, invalid gzip with a
correct outer checksum, invalid Mach-O, eleven CPUs and a placement
overlapping the stage must each fail without producing an output image.

The test starts at the post-verification boundary with a synthetic
extent. It does not validate a signed envelope. The production stage
still refuses T6000 before decompression. No bootable image is produced.

### J314s ARM64 handoff with the md0 root

Use the ten-extension storage collection and its matching QEMU trace.
The trace must reserve the exact length of the root. The earlier fixed
384 MiB reservation would place the top of a 368 MiB root 16 MiB too high.

```sh
j=../../../../results/j314s
probe=$(nix-build aura-j314s.nix --no-out-link)
python3 -B test_aura_md0.py "$probe" \
  "$j/lab/System/Library/Kernels/kernel.development.t6000" \
  "$storage/kernel" "$j/root.ext4" "$j/launchd-exact.json" --display
```

Set `storage` to the graphics-storage lab output. Omit `--display` for
headless boot arguments. The display test supplies the QEMU lab geometry
at the DRAM base plus 192 MiB, 3024 by 1964, 12096 bytes per row, display
mode 2 and depth flags 0x1001e. It checks the descriptor and range only.
It does not render pixels or test display hardware.

The Linux-only `--j314s-md0` path still requires the production chip
rejection. It checks record CRCs and inflates the kernel and RAM disk
using Aura's ARM64 objects. The C test compares the entire decoded disk
with the original file and reruns the root check at XNU command-line
offset 0x6c. It uses the actual fileset loader and ADT rewrite routines.
The parent compares the mapped image with the independent Mach-O model,
all layout fields and entry registers with the trace, and the full
revision-3 boot_args structure and memory-map entries with independent
expected bytes. A corrupted RAM disk record must fail before handoff.
Each subprocess gets a fresh seed. The temporary trees stay in memory.

The checked 117,816,896-byte record set exceeds the legacy packer's
60 MiB warning and the Mach-O Aura linker's 64 MiB payload reservation.
Raw stage chainloading has separate live heap and firmware overlap
constraints. Neither transport was exercised. The installed m1n1
`pdsf_file.c` reader also uses a three-argument `rust_load_image`
declaration, while pinned Aura's Rust export has six arguments. Physical
boot still needs a compatible verified transport, real firmware ranges
and the platform handoff. This check does not modify the release guard.

### Aura file reader ABI check

```sh
probe=$(nix-build aura-file.nix --no-out-link)
cat "$probe/marker.log" "$probe/startup.log"
cat "$probe/file-dispatch.txt"
```

This opt-in build adapts a private copy of the m1n1 file reader to
the pinned six-argument Aura Rust export. Both the upstream C prototype
and the Rust function are checked at compile time. A linker flag retains
the reader for inspection. There is no new call to it from startup.

The reader requests proxy status and refuses a proxy result. It passes
a null trial pointer with zero capacity. An empty non-null buffer could
consume a trial before the reader could reject it. The lab Rust change
checks for an `aura-try` marker during the directory scan for this path
and rejects the request without spending the marker. The tests cover
the marker policy and the ARM64 bounds check for truncated, inconsistent
and proxy-request inputs. Only a file with one bounded `aura_sig`
envelope can reach Aura's signature check. An audit-mode return alone
is insufficient. The reader also requires an actual verified result
covering the whole remaining file.

This test never invokes storage, accesses a boot partition, verifies
a signed file or launches a payload. The production chip restriction
and additional lab stop remain. The output contains reports and the
existing Linux startup test, with no installable bootloader.

For a smaller first-process test, see [the compact root instructions](compact-root.md).

### Offline signature enforcement

On aarch64 Linux, run `out=$(nix-build --no-out-link --option substitute false aura-signature.nix)` and `cat "$out/signature.log"`.
The build generates disposable Ed25519 seeds in memory and signs a PDSF config
and end record with Aura's own tool. It builds the file-reader variant with
enforcement enabled and a lab security version floor of 7. QEMU user mode runs
the stage's compiled C verifier with the same upstream Rust verification module
built for hosted ARM64. The test checks exact coverage and the unchanged T8103
guard on success. It checks modified data, a modified signature, an untrusted
key, rollback and the wrong record type, plus unsigned, truncated and trailing
data at the file boundary. Only the verdict log is installed. This covers the
in-memory verification path. It does not read storage or authenticate a complete
kernel, root filesystem or preceding boot stage.

### Full compact payload under an ephemeral lab key

From this directory on the ARM64 lab host with debugfs, Nix and Python,
use the same kernel collection, compact image and reports from the display
handoff test. Supply the matching virt-minimal BaseSystem output as an
independent comparison tree. Use Aura revision 11f47bfdc777da4dbbc44524ffe83883099c4c5e.

```sh
python3 -B signed-root.py "$aura/tools/secboot_sign.py" "$kc/kernel" \
  "$results/compact.ext4" "$results/panel192-launch.json" \
  "$results/panel192-handoff.json" "$basesystem"
```

The check compares launchd and dyld in a private snapshot to the reference
tree and verifies their CodeDirectory page hashes. It packs the same bytes,
generates a new disposable key and builds a hosted ARM64 verifier with just
the public key. A fresh key requires a new build each time. The snapshot
and signed bytes stay outside the Nix store. No deployable payload is saved.
The original ten small fixtures still run when no publicKey is provided.

A passing run authenticates the configuration, collection and RAM disk under
that test key and observes rejection of a one-bit change in each record.
It must also observe the production chip restriction. The key is generated
after reading the inputs and cannot authenticate their origin. This does
not supply XNU with a trusted signing identity or an AMFI policy.
