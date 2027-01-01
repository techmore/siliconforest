# T6000 CoreEntitlements header isolation

Apply [opaque-pmap.patch](opaque-pmap.patch) after the lab and diagnostic
configuration patches to build the T6000 DEVELOPMENT kernel. It requires no
additional compiler flags. The patch leaves the kernel's protection selection
and the CoreEntitlements headers alone.

The C and C++ consumers `bsd/vfs/vfs_bio.c` and `iokit/bsddev/IOKitBSDInit.cpp`
both included `vm/pmap_cs.h` indirectly and failed on its three by-value
`CEContext_t` fields. They need no access to the fields. For T6000,
the header now exposes opaque declarations of the existing profile, payload
and code directory types. All function prototypes remain available.

Only `osfmk/arm/pmap/pmap.c` and `bsd/kern/code_signing/ppl.c` use the
layouts in this source revision. Each selects the original definitions
before its first include. Future consumers requiring field access must do
the same. All other targets continue to see the original definitions.

## Reproduce the targeted build

Run from this directory on ARM64 Linux with Nix, Git, Python and clang.

```sh
export SF_T6000_XNU=/nix/store/1qn67l5nl7kjms0wsik8q3nsp5ncr5gx-siliconforest-upstream-base-source/src/Kernel/xnu
python3 -B test_layout.py -v
nix-build consumers.nix --no-out-link --max-jobs 1 --cores 5 \
  --arg selection "$(realpath ../../t6000-config/kernel-patches/*.patch)"
```

The three source checks compare preprocessed declaration sections, including
all three original CE fields and the T8103 control. The targeted build uses
the pinned source and kernel header exports and compiles `vfs_bio.o` and
`IOKitBSDInit.cpo` as ARM64 Mach-O objects. It does not link a kernel.

The two implementation files still require a [real V2 provider](../../t6000-headers/README.md).
Their original storage definitions and operation calls remain mandatory.
A full kernel build will stay blocked there without a compatible provider.

## Relocatable link

```sh
out=$(nix-build partial-link.nix --no-out-link --max-jobs 1 --cores 3 \
  --arg selection "$(realpath ../../t6000-config/kernel-patches/*.patch)")
cat "$out/counts.txt"
```

[partial-link.nix](partial-link.nix) invokes SiliconForest's Darwin linker
with `-r -Z -keep_private_externs -arch arm64 -platform_version macos 26.5 26.5`
on these two objects. `-Z` suppresses default library searches and the private
extern flag preserves symbols such as `_bufinit` across this intermediate link.
The output `ce-consumers.o` is a relocatable Mach-O object. It has no kernel
entry point. The probe checks Mach-O type and relocation records, compares
all externally defined names against the union of the input definitions, and
checks that unresolved names are the input imports minus the definitions.
It records both sets, their counts and the Mach-O headers beside the object.

These two inputs define 196 distinct external names. Neither object supplies
an import of the other. There are 186 distinct unresolved names, including
`_panic`, `_kalloc_ext` and `_vnode_close`. They still need other kernel
objects. This check does not provide or exercise CoreEntitlements.
