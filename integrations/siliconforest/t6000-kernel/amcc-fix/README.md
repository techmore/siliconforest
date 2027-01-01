# AMCC include selection for the T6000 development probe

The protected T6000 AMCC translation unit builds. Apple published the
[CTRR register operands and control masks](https://github.com/apple-oss-distributions/xnu/blob/e890dd3c5b68b2b8f7c726c8812e74cc347cb0ba/pexpert/pexpert/arm64/apple_arm64_regs.h#L268-L301)
in xnu-7195.81.3. Its [H13 configuration](https://github.com/apple-oss-distributions/xnu/blob/e890dd3c5b68b2b8f7c726c8812e74cc347cb0ba/pexpert/pexpert/arm64/H13.h#L29-L36)
selects Firestorm and HAS_CTRR. Its [startup code](https://github.com/apple-oss-distributions/xnu/blob/e890dd3c5b68b2b8f7c726c8812e74cc347cb0ba/osfmk/arm64/start.s#L239-L246)
combines region A privileged execute protection (bit 4) and MMU-on
write protection (bit 1) before locking.

The older release predates T6000. The pinned XNU selects H13 for
T6000 in pexpert/pexpert/arm64/board_config.h (lines 65–66). H13.h
sets HAS_CTRR, and apple_arm64_common.h selects CTRR version 2.
All eight operand encodings match both Apple's header and the
[checked m1n1 register inventory](../../t6000-headers/ctrr_registers.h).
The pinned amcc_rorgn.c (lines 593 and 602) requires the same two
named bits at EL1 and ACC EL2.

[amcc.patch](amcc.patch) applies with `-p1` at the renamed source root
or `-p4` from src/Kernel/xnu. Only the T6000 lab build without a
platform header uses the public definitions. Conflicting masks fail
at compile time. The original protection sequence is unchanged.

```sh
SF_T6000_XNU=/nix/store/1qn67l5nl7kjms0wsik8q3nsp5ncr5gx-siliconforest-upstream-base-source/src/Kernel/xnu python3 -B test_amcc.py -v
nix-build amcc.nix --cores 3 --max-jobs 1 --no-out-link
```

The four tests check the pinned source, header precedence, conflicting
masks and required integrity configuration. The second command builds
only amcc_rorgn.o after XNU setup and header generation. In the resulting
ARM64 object, llvm-objdump shows `_rorgn_lockdown` loading 0x12 into the
control register and 1 into the lock at both EL1 and conditional EL2.
The cluster state referenced by the object is defined in osfmk/arm64/cpu.c.
This checks code generation only. The kernel link, bootloader configuration
and live hardware lockdown remain unverified.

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
