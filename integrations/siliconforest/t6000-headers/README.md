# T6000 kernel header diagnostics

The full DEVELOPMENT build selects the CTRR and PPL backends. These probes
preserve that selection and operate on source copies. They produce no kernel
image. No target instruction is run.

## AMCC register names

The pinned XNU file `osfmk/arm64/amcc_rorgn.c` includes the unavailable
`memmap_types.h`. Removing only that include yields 13 errors for eight
register names and two policy masks. [amcc.nix](amcc.nix) instead provides
the register names from [the pinned m1n1 register table](https://github.com/omacom/m1n1/blob/121fcbf35d4501814b58ca5347926a4173b6a512/proxyclient/m1n1/apple_regs.json).
The EL1 names there lack XNU's `ARM64_REG_` prefix. The EL2 names lack
`ACC_`. The [public register inventory](https://gist.github.com/skochinsky/d2d3d74191dd8294f46b3fbaf04458de)
also lists the ACC names. Different register generations have aliases in the
table. The checks establish compiler encodings only, not that MMIO or
system register writes are safe on a J314s.

Run from this directory on ARM64 Linux with Nix, clang, llvm-objdump and Python 3.

```sh
export SF_M1N1=/nix/store/s9jq7x1vmwhgdazkayv02x7cbi320mdp-source
python3 -B test_registers.py -v
nix-build amcc.nix --no-out-link --max-jobs 1 --cores 5 \
  --arg selection "$(realpath ../t6000-config/kernel-patches/*.patch)"
```

The register test checks the table digest and compares all eight operands
after assembling and disassembling temporary ARM64 Mach-O files. It also
checks rejection without each required board and protection macro.

The second command is **expected to fail**. It selects only the real
`amcc_rorgn.o` target after XNU's normal setup and header generation.
The protected compile now stops at lines 593 and 602 with four diagnostics
for two missing masks, `CTRR_CTL_EL1_A_PXN` and
`CTRR_CTL_EL1_A_MMUON_WRPROTECT`. This remains the register-only control.
The [protected AMCC build](../t6000-kernel/amcc-fix/README.md) adds the
mask definitions from Apple’s earlier H13 XNU sources. That separate
target now compiles. Validation on T6000 hardware remains outstanding.

## CoreEntitlements V2

The other error is independent. `EXTERNAL_HEADERS/CoreEntitlements/V2/API.h`
only forward declares the context and kernel API. `osfmk/vm/pmap_cs.h`
embeds contexts by value at lines 226, 248 and 412, so the complete type is
required. The older `EntitlementsPriv.h` defines `CEQueryContext`, a different
type with no demonstrated layout or lifetime compatibility.

The pinned code also needs a real V2 provider registered through
`libkern/amfi/amfi.c`. Its consumers require `CEElement_t`, `CEBuffer_t`,
`CEReturn_t` and the following kernel API entries. Inspect the pinned source
without linking or invoking the code.

```sh
rg -o --no-filename 'libCoreEntitlements->[A-Za-z0-9_]+' "$SF_T6000_XNU" | sort -u
```

- contextAccelerate, contextCheckAcceleration, contextEvaluateAcceleration
- contextGetLegacyContext, contextInitWithTypeLegacy, contextValueForKey
- elementGetCEBuffer, elementMatchBool

A compatible provider and its tests must establish the actual layout,
ownership, initialization and policy results. No guessed structures,
placeholder callbacks or protection changes are included.
