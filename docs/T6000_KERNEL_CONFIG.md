# T6000 kernel configuration check

State: 31 December 2026, for roadmap issue #24 (SF-A). **No kernel recipe has a T6000 configuration.**
An opt-in patch selects T6000 for this check only; a kernel build with it would stop at `#error`.
`tools/t6000_kernel_config.py` compares what the pinned XNU source would configure with the facts of a
J314s (M1 Pro). It is run by hand; no build, launcher, hardware gate or release default uses it. Background: [M1_PRO_COMPATIBILITY.md](M1_PRO_COMPATIBILITY.md).

```sh
XNU=/nix/store/1qn67l5nl7kjms0wsik8q3nsp5ncr5gx-siliconforest-upstream-base-source/src/Kernel/xnu
python3 tools/t6000_kernel_config.py check --xnu $XNU                    # 77: T6000 is blocked
python3 tools/t6000_kernel_config.py check --xnu $XNU --diagnostic       # 77: selected, still blocked
python3 tools/t6000_kernel_config.py check --xnu $XNU --config T8103     # 77: T8103 defaults on a T6000
python3 tools/t6000_kernel_config.py check --xnu $XNU --config T8103 \
    --facts fixtures/apple-platform/t8103-j293.json                      # 0: the control
python3 -m unittest tests.test_t6000_kernel_config -v                    # no kernel source needed
SF_T6000_XNU=$XNU python3 -m unittest tests.test_t6000_kernel_config -v  # adds PinnedSourceTests
```

It needs `git`, GNU `make` and `clang` (`--make`, `--clang`, or `MAKE` and `CLANG` for the tests).
`--diagnostic` and `PinnedSourceTests` also need `tcsh`, `unifdef` and `cmake`.
`nix-store -q --hash` of the tree above equals `baseRename.narHash` in `sources.lock`. The tool itself
checks the SHA-256 of the files it inspects and refuses others; it does not download a source.

## What it runs

1. It copies the inspected files and applies the patches of `rebase/kernel.nix` that touch them, so
   it sees the lab's kernel source. A test keeps the patch list equal to the recipe.
2. GNU make evaluates `MakeInc.def.in` for the machine configuration.
3. clang preprocesses `board_config.h`, `proc_reg.h`, `start.s` and `caches_asm.s`, and lists the
   includes of `amcc_rorgn.c`, with the flags from step 2.

Without `--diagnostic`, T6000 has no flags, so the check borrows T8103's and replaces the board macro.
Its `board.*` and `source.*` rows answer "what if T6000 were selected the way T8103 is", and `flags_from` says so.

## The diagnostic selection

`--diagnostic` also applies
`integrations/siliconforest/t6000-config/kernel-patches/0001-xnu-t6000-diagnostic-configuration.patch`
to the temporary copy. `rebase/kernel.nix` does not list it, and a test fails if another recipe or tool names it.
It adds:

- T6000 to `SUPPORTED_ARM64_MACHINE_CONFIGS` and to the large-memory list;
- `MACHINE_FLAGS_ARM64_T6000`: T8103's flags with the T6000 board macro;
- `MASTER.arm64.t6000`: the lab's T8103 file with another header;
- a `CMakeLists.txt` rule that refuses RELEASE and KASAN for T6000, as the T8103 rule does.

It leaves `board_config.h` and the guards of the two `m1_*.inc` files alone. The check then uses T6000's
own flags and adds these rows, with T8103 as the control:

| Check | Result for T6000 |
|---|---|
| `selection.layout` | match: link address `0xfffffe0007004000`, collection `0xfffffe0006000000` |
| `selection.flags` | match: only the two flags that name the machine differ |
| `selection.master-options` | match: XNU's `doconf` selects the same 213 DEVELOPMENT and 217 DEBUG lines |
| `selection.kernel-configs` | match: `cmake` refuses RELEASE and KASAN |
| `selection.control` | match: T8103's flags, layout, options and refusals are the same without the patch |

The four `target.*` blockers in the table below then match. `board.private-selectors`,
`source.private-header`, `source.start` and `source.caches` stay blocked, `source.el2-entry` stays
unproven, and the exit code stays 77.

## Result without the diagnostic patch

| Check | T6000 on J314s | T8103 on J314s | T8103 on J293 |
|---|---|---|---|
| `target.soc` | match | **blocked** | match |
| `target.supported` | **blocked**: not in `SUPPORTED_ARM64_MACHINE_CONFIGS` | match | match |
| `target.flags` | **blocked**: no `MACHINE_FLAGS_ARM64_T6000` | match | match |
| `target.geometry` | **blocked**: not in the `ARM_LARGE_MEMORY` list | match | match |
| `target.master` | **blocked**: no `MASTER.arm64.t6000` | match | match |
| `board.section` | match | match | match |
| `board.physical-address` | match: 42 bits | **blocked**: 40 bits | match |
| `board.cpu-count` | match: 20, needs 10 | **blocked**: 8 | match |
| `board.cpu-clusters` | match: 6, needs 3 | **blocked**: 2 | match |
| `board.cluster-ids` | match: up to 10, needs 2 | **blocked**: up to 1 | match |
| `board.private-selectors` | **blocked**: CTRR, `PMAP_CS`, `XNU_MONITOR` on | match | match |
| `source.private-header` | **blocked**: wants `memmap_types.h` | match | match |
| `source.start` | **blocked**: `#error` in `m1_progress_entry.inc` | match | match |
| `source.caches` | **blocked**: `#error` in `m1_cache_helpers.inc` | match | match |
| `source.el2-entry` | **unproven**: that code is for T8103 only | match | match |

T8103's `TCR_IPS_VALUE` is 40 bits and T6000's memory starts at exactly 2^40, so a T8103 kernel can
map none of it.

## What a T6000 configuration still needs

1. **Selection**: done in the diagnostic patch only. A kernel recipe may take it after points 2 to 5.
2. **CTRR and PPL**: the T6000 section of `board_config.h` has no switch to leave them out, as
   T8103's has. `SILICONFOREST_NO_KERNEL_INTEGRITY` would not do it alone: that section ignores it
   and keeps `PMAP_CS` and `XNU_MONITOR`.
3. **Early console**: `m1_progress_entry.inc` writes to `0x235200000`. T6000's uart0 is at
   `0x39b200000`. Do not just widen the guard.
4. **Cache helpers**: `m1_cache_helpers.inc` has to be reviewed for T6000 before its guard admits it.
5. **EL2 entry**: decide whether the loader enters at EL1 or EL2, and extend the code in `start.s`
   if it is EL2.
6. Then a build, with an image identity of its own. The existing image check accepts only T8103.

## Not established

- That a T6000 kernel compiles, links or boots. Preprocessing three files is no evidence of that.
- That T8103's MASTER options suit an M1 Pro. The check shows only that both machines select the same.
  The preprocessing does not use those options either: they reach the sources through a build.
- The Apple device tree of a J314s. XNU reads its topology from that tree; the CPU numbers here are
  from Linux's, and the fixture's 8 GiB memory size is a placeholder.
- Anything outside the configuration: AICv2, DART, PMGR, MCC, the watchdog and recovery stay open in
  [M1_PRO_COMPATIBILITY.md](M1_PRO_COMPATIBILITY.md). No boot experiment follows from this check.
