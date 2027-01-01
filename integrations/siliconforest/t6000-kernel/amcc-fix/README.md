# AMCC include selection for the T6000 development probe

The kernel object is **blocked**. The pinned m1n1 inventory describes
register operands but supplies no control bit definitions for
`CTRR_CTL_EL1_A_PXN` or `CTRR_CTL_EL1_A_MMUON_WRPROTECT`. The pinned
XNU source uses both at EL1 and EL2. The Apple device tree's AMCC and IOA
lock groups describe separate memory controller registers and cannot
establish the CPU control masks.

[amcc.patch](amcc.patch) applies with `-p1` at the renamed source root,
or `-p4` from src/Kernel/xnu. The accompanying recipe copies the
[checked register operands](../../t6000-headers/ctrr_registers.h) beside
osfmk/arm64/amcc_rorgn.c. The patch changes only the private include.
The original header wins when present. Without it, the T6000 lab target
uses those eight known register names and requires both policy masks at
compile time. There are no default values, new link symbols or changes to
lock programming. Nonzero disjoint masks are necessary but cannot prove
the bit positions. A reviewed, authoritative provider is still required.

Run from this directory with clang, Python 3, Git and Nix on aarch64 Linux.

```sh
SF_T6000_XNU=/nix/store/1qn67l5nl7kjms0wsik8q3nsp5ncr5gx-siliconforest-upstream-base-source/src/Kernel/xnu python3 -B test_amcc.py -v
nix-build amcc.nix --cores 3 --max-jobs 1 --no-out-link
```

The first command checks the exact pinned source, unchanged code around
the include and three header-selection cases. The second selects only
amcc_rorgn.o after XNU setup and header generation. It currently fails
at the explicit requirement and the two original uses of both masks.
No full build or register access occurs.

## Startup object references

The separate [startup check](startup-check.nix) inherits the parent
startup-only diagnostic configuration. It does not exercise the protected
AMCC build. The [assembly patch](sleep-token.patch) moves only the export
of SleepToken into the same WITH_CLASSIC_S2R condition as its storage.
This avoids advertising an undefined global when classic suspend is
absent. The label and storage remain unchanged when enabled.

```sh
export SF_T6000_XNU=/nix/store/1qn67l5nl7kjms0wsik8q3nsp5ncr5gx-siliconforest-upstream-base-source/src/Kernel/xnu
out=$(nix-build startup-check.nix --no-out-link --cores 3)
python3 -B check_startup.py "$out/start.o" "$SF_T6000_XNU"
```

The audit uses llvm-nm and llvm-objdump, optionally selected via LLVM_NM
and LLVM_OBJDUMP. It exits 77 for any unknown symbol. The existing
diagnostic start.o referenced 17 undefined names. Only _SleepToken
lacked any relocation. Fifteen names have candidate definitions in
the pinned XNU sources. The executable header comes from the final
Mach-O link. Finding a source definition does not establish availability
in an actual kernel build or resolve other objects' dependencies.

The targeted ARM64 build passed. Compared with the original startup
probe, the patched symbol table dropped only `_SleepToken`. The generated
`assym.s` and disassembled instructions matched. The audit found zero
unknown names among the remaining 16 undefined symbols.
