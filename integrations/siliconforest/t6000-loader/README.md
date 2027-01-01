# J314s address layout and ARM64 entry test

From this directory on aarch64-linux, enter the pinned shell with
`nix-shell --pure`. Supply an existing unmodified RELEASE_ARM64_VIRT
kernel collection for the default control.

```sh
python3 -B check.py /path/to/virt/collection/kernel
```

To select the lab T6000 path, supply both artifacts. This first runs
`t6000-collection/check_collection.py`'s `inspect_pair` on the exact bytes
under test. A mismatched VIRT pair is rejected with exit 77.

```sh
python3 -B check.py --t6000-kernel /path/to/kernel.development.t6000 /path/to/collection/kernel
```

The default run compiles the existing b1 host driver and pdsf.c with ASan
and UBSan. It checks a truncated fileset, compares pdsf_macho_info and every
pdsf_macho_load output byte against the existing b1 model, then compares
pdsf_layout against automatic and fixed placements. It also tests
insufficient RAM, misalignment and overlap with the stage.

The public J314s fixture supplies a 1 TiB base and placeholder 8 GiB size.
The existing test_b1 high-water offset, reserve and payload sizes are model
inputs. The synthetic J314s tree is zero-padded to that startup tree size.
Firmware, trust cache and ramdisk space are reserved in the arithmetic only.

QEMU virt TCG maps a low RAM bank at the modeled addresses via a temporary
EL1 translation table. The harness supplies the boot_args prefix in memory,
sets x0 and branches to the exact loaded entry. The default test observes
the entry and its first direct branch destination via a private Unix GDB
socket, then terminates the VM. The guest needs only the first 512 MiB for
this test. The test exercises neither a native EL2 transition nor a complete
XNU boot. Firmware, real DRAM geometry, device initialization, carve-outs
and hardware support remain unverified.

## Bootstrap check

To exercise the next step in the pinned startup assembly, add
`--bootstrap` to either command. QEMU stops on the DSB ISH immediately
before the branch into common_start. The test checks that x20 still holds
boot_args, that x25 names an aligned four-page allocation, and that
XNU's low and high L1 entries reference L2 tables mapping the same initial
32 MiB block. These are tables built by guest code. QEMU is still using the
harness's translation regime. The test stops before XNU switches to its own
tables or initializes any devices.

`./lab-check` builds the isolated development kernel, verifies its matching
link files, builds the codeless collection, and runs this check. It accepts
an existing absolute lab output directory as its only optional argument.
Run with Nix, Python 3.11+, cc with ASan and UBSan, clang, llvm-objcopy and
qemu-system-aarch64 on PATH. No system installation is performed.

## T6000 MMU checkpoint

Use `--stage2` in place of `--bootstrap` with the matching T6000 pair.
This is a separate QEMU EL2 translation harness. The CPU enters XNU at
EL1 with the stage 1 MMU off. A three-level 4 KiB stage 2 translation
maps 512 MiB of IPA space at 1 TiB to QEMU RAM. The harness stops after
observing XNU enable its own MMU and reading the matching instruction at
the high kernel mapping. It verifies that the Apple CPU_OVRD read then
vectors into the high exception table on generic QEMU. Exit 0 means this
expected stop was observed. No faulting instruction is skipped. This
does not establish arm_init entry, device initialization or hardware boot.
The stage 2 name refers to address translation, not the m1n1 bootloader.
