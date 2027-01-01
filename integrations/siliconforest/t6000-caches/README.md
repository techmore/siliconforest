# T6000 cache assembly probe

This opt-in experiment compiles XNU's cache routines in temporary storage.
It does not change a build recipe, link a kernel or run privileged instructions.

From the repository root, use Python 3, Git, GNU make, clang with Darwin
ARM64 support, llvm-nm and llvm-objdump. Tested with clang and LLVM 21.1.8.

```sh
export SF_T6000_XNU=/nix/store/1qn67l5nl7kjms0wsik8q3nsp5ncr5gx-siliconforest-upstream-base-source/src/Kernel/xnu
python3 -B integrations/siliconforest/t6000-caches/test_caches.py -v
```

## Scope

The probe uses [the pinned kernel check](../../../tools/t6000_kernel_config.py)
to copy sources, apply the existing M1 patches and select T6000 using
the [diagnostic configuration](../t6000-config/kernel-patches/0001-xnu-t6000-diagnostic-configuration.patch).
It borrows the [board probe's compiler arguments](../t6000-kernel/test_board.py)
without applying its board patch. It requires HAS_CTRR, KERNEL_INTEGRITY_CTRR,
PMAP_CS, PMAP_CS_ENABLE, XNU_MONITOR, clustered cores and 42-bit physical
addressing. These selectors say nothing about whether the corresponding
backends work. The [entry link](../t6000-kernel/entry-link.nix) builds this unit with the generated offsets and the protected board configuration.

For this object alone, the test removes the single include of generated
`assym.s` in both temporary inputs. This unit needs no generated offsets.
No replacement offset values or fallback implementations are supplied.
The test checks the exact seven ordinary unresolved kernel references,
including the preemption helpers and physical and virtual base addresses.
A full build still needs its own generated headers.

Only `SF_T6000_CACHE_PROBE=1` admits the T6000 wrappers in this temporary
configuration. The test checks rejection of missing or zero opt-in, T8103
with opt-in, mixed boards, missing bring-up, missing development mode,
RELEASE, KASAN and SPTM. Its two mode checks use the same make-derived
machine flags with explicit DEBUG or DEVELOPMENT preprocessor selection.
They do not run either full XNU build.

## Source audit and result

The pinned `osfmk/arm64/caches_asm.s` supplies the clean loop and
enable/disable macros. The lab's [M1 patch](../m1-bringup/kernel-patches-tip/0001-xnu-m1-bringup-on-upstream-t8103.patch)
adds the four callable wrappers in `m1_cache_helpers.inc`. The test pins
`pexpert/pexpert/arm64/apple_arm64_regs.h`, `H13.h` and `osfmk/arm64/asm.h`
alongside the kernel check's pins. The H13 configuration uses a 64-byte
maintenance stride and a 128-byte maximum L2 line size. These have different
purposes.

The DEBUG and DEVELOPMENT probes each produced an ARM64 Mach-O object equal
byte for byte to their T8103 control. The T8103 object also matched before
and after the probe patch. The disassembly check for the single-range wrapper
finds the zero-length branch, DAIF save and masking, MPIDR-based choice of
EHID4 or HID4, barriers around the DC CIVAC loop, and restoration of the
selected register and DAIF. The caller must already have disabled preemption
and supplied a non-wrapping kernel virtual range. The batch wrapper relies
on the caller preserving CPU affinity and bracketing maintenance correctly.

This checks generated code only. On T6000, the actual MPIDR mapping,
permission to access the implementation-specific registers at the entry
exception level, bit 11 semantics, cache behavior and callers' preemption
contracts remain unverified. Do not infer native boot readiness from object
equivalence.
